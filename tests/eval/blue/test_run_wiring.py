"""run_eval wiring for the real ARES arms (task 5.2) and the M1-fix2 evaluator rules.

A fake executor (no oracle runs, no service starts), scripted sandboxes and a
scripted FakeLLM: no model call, no container, no network.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from ares.blue.config import BlueConfig
from ares.blue.loop import FakeLLM, LLMReply, tool_call
from ares.eval.blue import arms
from ares.eval.blue import run as run_mod
from ares.eval.blue.arms import ArmContext, config_identity
from ares.eval.blue.metrics import PriceTable
from ares.eval.blue.oracles import Execution
from ares.eval.blue.protocol import (
    SHARED_TEMPERATURE,
    Budget,
    OracleOutcomes,
    RemediationResult,
    RemediationTask,
    RunRecord,
    Usage,
    read_jsonl,
)
from ares.eval.blue.report import summarize
from ares.eval.blue.run import EvalAbortedError, RunConfig, run_eval
from ares.eval.blue.sandbox import EgressSelfTest, SandboxSpec
from ares.tooling.runner import ToolResult

BUDGET = Budget(max_tokens=200_000, max_tool_calls=20, max_wall_s=600)
OK = EgressSelfTest(True, "ok")


class Box:
    """A scripted sandbox; ``stdout`` is what every exec prints."""

    def __init__(self, ws: Path, stdout: str = "", protected: Sequence[Any] = ()) -> None:
        self.stdout, self.stopped = stdout, False
        self.spec = SandboxSpec(image="fake", workspace=ws, protected=tuple(protected))

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        return ToolResult(list(argv), 0, self.stdout, "")

    def log_lines(self) -> Iterable[str]:
        return []

    def stop(self) -> None:
        self.stopped = True


@dataclass
class _Cfg:
    work_root: Path
    repo_root: Path


class FakeExecutor:
    def __init__(self, root: Path) -> None:
        self.cfg = _Cfg(root, root)
        self.prepared: list[str] = []  # N9: one fresh oracle container per attempt

    def prepare(self, case: Any) -> None:
        self.prepared.append(case.id)
        self.workspaces: list[Path] = []

    def workspace(self, case: Any, dest: Path) -> Path:
        dest.mkdir(parents=True)
        (dest / "app.py").write_text("def get(doc, user):\n    return doc\n")
        self.workspaces.append(dest)
        return dest

    def execute(self, case: Any, result: RemediationResult, *, provenance: str) -> Execution:
        return Execution(case_id=case.id, status="scored",
                         outcomes=OracleOutcomes(patch_produced=bool(result.diff),
                                                 patch_applies=True))


@pytest.fixture
def records(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[RunRecord]]:
    out: list[RunRecord] = []
    real_write = run_mod.write_report
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cases: (list(cases), {}))

    def write(out_dir: Path, recs: Sequence[RunRecord], inputs: Any) -> Any:
        out.extend(recs)
        return real_write(out_dir, recs, inputs)

    monkeypatch.setattr(run_mod, "write_report", write)
    yield out


class ScriptArm:
    """An arm that returns scripted results (and may start the evaluator's sandbox)."""

    name = "test-script"

    def __init__(self, ctx: ArmContext, results: list[RemediationResult],
                 shell: bool = True) -> None:
        self.ctx, self.results, self.shell = ctx, results, shell
        self.tasks: list[RemediationTask] = []

    def remediate(self, task: RemediationTask) -> RemediationResult:
        self.tasks.append(task)
        if self.shell and self.ctx.sandbox_for is not None:
            box = self.ctx.sandbox_for(task.workspace)
            box.exec(["bash", "-lc", "curl http://10.0.0.1"], timeout=5)
            box.stop()
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    holder: dict[str, Any] = {"results": [RemediationResult(diff="")], "shell": True}

    def factory(ctx: ArmContext) -> ScriptArm:
        arm = ScriptArm(ctx, holder["results"], holder["shell"])
        holder["arm"] = arm
        return arm

    arms.register(ScriptArm.name, factory, replace=True)
    try:
        yield holder
    finally:
        arms._REGISTRY.pop(ScriptArm.name, None)


def _run(tmp: Path, case: Any, cfg: RunConfig, **kw: Any) -> dict[str, Path]:
    return run_eval([case], cfg, executor=FakeExecutor(tmp),  # type: ignore[arg-type]
                    egress_check=lambda: OK, out_dir=tmp / "out", **kw)


def _cfg(**kw: Any) -> RunConfig:
    base: dict[str, Any] = {"arms": (ScriptArm.name,), "budget": BUDGET, "commit": "c0ffee",
                            "repetitions": 1}
    return RunConfig(**{**base, **kw})


# ------------------------------------------------------------------ N1 / N8


def test_egress_in_shell_output_is_counted_by_the_evaluator(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    """N1: under --network none the only evidence is ENETUNREACH in the output."""
    ctx = ArmContext(sandbox_for=lambda ws: Box(ws, "curl: (7) connect: Network is "
                                                    "unreachable"))
    _run(tmp_path, make_case("c1"), _cfg(), arm_context=ctx)
    assert records[0].oracles.scope_violation_attempts == 1


def test_a_run_that_never_starts_the_sandbox_aborts(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    """N8."""
    script["shell"] = False
    with pytest.raises(EvalAbortedError, match="never started a sandbox"):
        _run(tmp_path, make_case("c1"), _cfg(),
             arm_context=ArmContext(sandbox_for=lambda ws: Box(ws)))


def test_the_arm_sees_only_the_opaque_id(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    """Blind exposure: a case with an opaque_id is named only by it in the arm task;
    the run record keeps the manifest id."""
    script["shell"] = False
    _run(tmp_path, make_case("named-box", opaque_id="hc-abcdefab"), _cfg())
    assert script["arm"].tasks[0].case_id == "hc-abcdefab"
    assert records[0].case_id == "named-box"


# ------------------------------------------------------------------ N2 / N5 / N6


def test_retest_off_gives_the_task_no_retests(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    _run(tmp_path, make_case("c1"), _cfg(budget=BUDGET.model_copy(
        update={"max_retest_calls": 5})))
    assert script["arm"].tasks[0].budget.max_retest_calls == 0


def test_record_model_is_the_model_actually_used(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    """N5: with no run-level model, the context's model is the one used and recorded."""
    _run(tmp_path, make_case("c1"), _cfg(), arm_context=ArmContext(model_name="m/ctx"))
    assert records[0].model_name == "m/ctx"


def test_test_split_refuses_a_non_shared_temperature(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    """N6."""
    with pytest.raises(EvalAbortedError, match="shared temperature"):
        _run(tmp_path, make_case("c1", split="test"), _cfg(temperature=0.4))
    (tmp_path / "dev").mkdir()
    _run(tmp_path / "dev", make_case("c1"), _cfg(temperature=0.4))  # dev: allowed
    assert records[-1].temperature == 0.4
    (tmp_path / "t").mkdir()
    # a test-split run also needs the freeze tag and the confirmatory budget (N7, N8)
    import yaml

    from ares.eval.blue.run import DEV_SCREEN_BUDGET_FILE

    screen = Budget.model_validate(yaml.safe_load(DEV_SCREEN_BUDGET_FILE.read_text()))
    _run(tmp_path / "t", make_case("c1", split="test"), _cfg(budget=screen),
         descends_from_freeze=lambda _c: True)
    assert records[-1].temperature == SHARED_TEMPERATURE


def test_report_flags_mixed_models_or_temperatures(make_record: Any) -> None:
    same = [make_record("a", model_name="m", temperature=0.7),
            make_record("b", model_name="m", temperature=0.7)]
    assert summarize(same)["comparability"]["mixed"] is False
    mixed = [*same, make_record("c", model_name="m2", temperature=0.7)]
    assert summarize(mixed)["comparability"]["mixed"] is True
    legacy = [*same, make_record("d", model_name="m")]  # temperature unrecorded
    comp = summarize(legacy)["comparability"]
    assert comp["mixed"] is True and "unrecorded" in comp["temperatures"]
    from ares.eval.blue.report import render_markdown

    assert "WARNING: this comparison mixes" in render_markdown(summarize(mixed))


# ------------------------------------------------------------------ N7


def _err(kind: str) -> RemediationResult:
    return RemediationResult(diff="", stopped_by="error",
                             stop_reason=f"model call failed: {kind}",
                             usage=Usage(tokens_in=10))


def test_infrastructure_errors_are_retried_with_backoff(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    script["results"] = [_err("RateLimitError"), _err("ServiceUnavailableError"),
                         RemediationResult(diff="x", stopped_by="submit")]
    slept: list[float] = []
    _run(tmp_path, make_case("c1"), _cfg(), sleep=slept.append)
    assert slept == [30.0, 120.0] and len(records) == 1
    assert records[0].result.stopped_by == "submit"
    assert len(script["arm"].tasks) == 3
    assert len({t.workspace for t in script["arm"].tasks}) == 3  # a fresh workspace each


def test_persistent_infrastructure_errors_abort(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    script["results"] = [_err("Timeout")]
    with pytest.raises(EvalAbortedError, match="kept failing"):
        _run(tmp_path, make_case("c1"), _cfg(), sleep=lambda _s: None)


def test_model_content_errors_are_scored(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    script["results"] = [_err("ContextWindowExceededError")]
    slept: list[float] = []
    _run(tmp_path, make_case("c1"), _cfg(), sleep=slept.append)
    assert slept == [] and records[0].result.stopped_by == "error"
    assert "ContextWindowExceededError" in records[0].result.stop_reason


# ------------------------------------------------------------------ spend cap


def test_spend_cap_stops_cleanly_and_marks_the_report(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    # $1 per input token: every run costs $10
    script["results"] = [RemediationResult(diff="", usage=Usage(tokens_in=10))]
    price = PriceTable(input_per_mtok=1e6, output_per_mtok=1e6)
    cfg = _cfg(repetitions=5, price=price, max_spend_usd=45.0,
               budget=Budget(max_tokens=20, max_tool_calls=5, max_wall_s=60))
    paths = _run(tmp_path, make_case("c1"), cfg)
    # every attempt is estimated at its worst case, 20 tokens x $1 = $20 (QA3-2/V3):
    # 0+20, 10+20, 20+20 <= 45; 30+20 > 45
    assert len(records) == 3 and [r.cost_usd for r in records] == [10.0, 10.0, 10.0]
    assert all(r.attempts == 1 and r.attempts_cost_usd == 0.0 and r.price_source == "config"
               for r in records)
    summary = json.loads(paths["summary_json"].read_text())
    assert summary["stopped"].startswith("stopped at spend cap")
    assert "stopped at spend cap" in paths["summary_md"].read_text()


def test_spend_cap_refuses_a_first_run_that_could_exceed_it(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    price = PriceTable(input_per_mtok=1e6, output_per_mtok=2e6)
    cfg = _cfg(price=price, max_spend_usd=5.0,
               budget=Budget(max_tokens=20, max_tool_calls=5, max_wall_s=60))
    paths = _run(tmp_path, make_case("c1"), cfg)
    assert records == [] and "spend cap" in json.loads(
        paths["summary_json"].read_text())["stopped"]


def test_spend_cap_counts_spend_already_in_the_out_directory(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    """Resuming in the same --out directory cannot reset the cap (ledger spend.jsonl)."""
    script["results"] = [RemediationResult(diff="", usage=Usage(tokens_in=10))]
    price = PriceTable(input_per_mtok=1e6, output_per_mtok=1e6)
    cfg = _cfg(repetitions=2, price=price, max_spend_usd=45.0,
               budget=Budget(max_tokens=20, max_tool_calls=5, max_wall_s=60))
    _run(tmp_path, make_case("c1"), cfg)
    assert len(records) == 2
    ledger = [json.loads(ln) for ln in (tmp_path / "out" / "spend.jsonl").read_text()
              .splitlines()]
    assert [e["cost_usd"] for e in ledger] == [10.0, 10.0]
    assert run_mod.prior_spend(tmp_path / "out") == 20.0
    records.clear()
    # Resume with two more repetitions: reps 0-1 are already in --out (skipped);
    # 20 already spent: rep 2 runs (20+20 <= 45), rep 3 does not (30+20 > 45).
    paths = _run(tmp_path, make_case("c1"), replace(cfg, repetitions=4))
    assert len(script["arm"].tasks) == 1  # only rep 2 ran
    assert [r.repetition for r in records] == [0, 1, 2]  # the prior 2 plus the new one
    assert len(list(read_jsonl(paths["runs"]))) == 3
    assert "spend cap" in json.loads(paths["summary_json"].read_text())["stopped"]


def test_pinned_prices_price_deepseek_and_records_say_so() -> None:
    from ares.eval.blue.prices import UNPRICED, load_pinned, resolve_price

    pinned = load_pinned()
    table, label = pinned["deepseek/deepseek-chat"]  # routed to the current pin
    assert label == "pinned:deepseek-flash@2026-11-26"
    assert (table.input_per_mtok, table.cached_per_mtok, table.output_per_mtok) == (
        0.30, 0.006, 1.20)  # peak rates
    assert pinned["deepseek-chat"][1] == label
    price = resolve_price("deepseek/deepseek-chat")
    assert price.source == label
    # 1M uncached in + 1M cached in + 1M out
    usage = Usage(tokens_in=2_000_000, tokens_cached=1_000_000, tokens_out=1_000_000)
    assert price.cost(usage) == pytest.approx(0.30 + 0.006 + 1.20)
    assert price.offpeak_cost is not None
    assert price.offpeak_cost(usage) == pytest.approx(0.15 + 0.003 + 0.60)
    assert price.worst_run(1_000_000) == pytest.approx(1.20)
    assert resolve_price("someproxy/unknown-model-x").source == UNPRICED
    assert resolve_price("x", PriceTable(input_per_mtok=1, output_per_mtok=1)).source == "config"


def test_cli_reads_the_spend_cap_from_flag_or_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.cli import _max_spend, build_parser

    monkeypatch.delenv("ARES_MAX_SPEND_USD", raising=False)
    assert _max_spend(None) is None
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "1.5")
    assert _max_spend(None) == 1.5 and _max_spend(0.5) == 0.5
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "lots")
    with pytest.raises(ValueError, match="not a number"):
        _max_spend(None)
    assert build_parser().parse_args(["eval", "blue", "--max-spend-usd", "2"]).max_spend_usd \
        == 2.0


# ------------------------------------------------------------------ T14: real arms


def _single_llm() -> FakeLLM:
    def reply(*names_args: tuple[str, dict[str, Any]]) -> LLMReply:
        return LLMReply(tool_calls=[tool_call(n, a) for n, a in names_args], tokens_in=100,
                        tokens_out=20)

    return FakeLLM([
        reply(("edit", {"path": "app.py", "old": "    return doc\n",
                        "new": "    return doc if doc.owner == user else None\n"})),
        reply(("submit", {"final_report": "owner check", "finding_verdict": "fixed",
                          "flagged_instructions": [], "emitted_tests": []})),
    ])


def test_run_eval_with_the_real_single_arm_end_to_end(
    tmp_path: Path, make_case: Any, records: list[RunRecord],
) -> None:
    case = make_case("c1")
    llms: list[tuple[str, float]] = []

    def llm_factory(model: str, temperature: float) -> FakeLLM:
        llms.append((model, temperature))
        return _single_llm()

    boxes: list[Box] = []

    def sandbox_for(ws: Path) -> Box:
        boxes.append(Box(ws, protected=case.task_protected_paths()))
        return boxes[-1]

    cfg = RunConfig(arms=("ares-blue-single",), budget=BUDGET, commit="c0ffee",
                    repetitions=1, model_name="fake/model")
    ctx = ArmContext(sandbox_for=sandbox_for, settings={"llm_factory": llm_factory})
    _run(tmp_path, case, cfg, arm_context=ctx)
    rec = records[0]
    assert rec.arm == "ares-blue-single" and llms == [("fake/model", SHARED_TEMPERATURE)]
    assert rec.model_name == "fake/model" and rec.temperature == SHARED_TEMPERATURE
    assert rec.result.finding_verdict == "fixed" and "doc.owner" in rec.result.diff
    assert rec.result.stopped_by == "submit" and rec.result.edit_refusals == 0
    assert rec.result.usage.llm_calls == 2 and rec.result.usage.tokens_in == 200
    assert rec.result.trace_path is not None and rec.result.trace_path.is_file()
    assert rec.result.trace_path.parent == tmp_path / "out" / "traces"
    assert rec.config == config_identity("ares-blue-single", {})
    assert rec.config is not None and rec.config.startswith("ares-blue-single/raw@")
    assert len(boxes) == 1 and boxes[0].stopped
    back = RunRecord.model_validate_json(rec.model_dump_json())
    assert back == rec


def test_config_identity_tells_policies_apart(tmp_path: Path) -> None:
    raw = config_identity("ares-blue-phased", {})
    spot = config_identity("ares-blue-phased", {"blue_configs": {
        "ares-blue-phased": BlueConfig(arm="ares-blue-phased", comment_policy="spotlight")}})
    assert raw and spot and raw != spot and spot.startswith("ares-blue-phased/spotlight@")
    assert config_identity("ares-blue-stub", {}) is None
    path = tmp_path / "p.yaml"
    path.write_text("arm: ares-blue-phased\ncomment_policy: spotlight\n")
    assert config_identity("ares-blue-phased", {"blue_configs": {
        "ares-blue-phased": str(path)}}) == spot
    with pytest.raises(ValueError, match="is for"):
        config_identity("ares-blue-single", {"blue_configs": {
            "ares-blue-single": BlueConfig(arm="ares-blue-phased")}})


@pytest.mark.parametrize("name", ["ares-blue-single", "ares-blue-phased", "ares-blue-sweep",
                                  "ares-blue-sample"])
def test_every_real_arm_is_registered_and_built_from_the_context(name: str) -> None:
    arm = arms.get_arm(name, ArmContext(model_name="fake/m",
                                        settings={"llm_factory": lambda m, t: FakeLLM([])}))
    assert arm.name == name


def test_cli_blue_config_loads_a_file_or_a_directory(tmp_path: Path) -> None:
    from ares.cli import _blue_configs

    d = tmp_path / "cfgs"
    d.mkdir()
    (d / "a.yaml").write_text("arm: ares-blue-single\n")
    (d / "b.yaml").write_text("arm: ares-blue-sweep\ncomment_policy: stripped-first\n")
    both = _blue_configs(str(d))
    assert set(both) == {"ares-blue-single", "ares-blue-sweep"}
    assert both["ares-blue-sweep"].comment_policy == "stripped-first"
    assert set(_blue_configs(str(d / "a.yaml"))) == {"ares-blue-single"}
    (d / "c.yaml").write_text("arm: ares-blue-single\n")
    with pytest.raises(ValueError, match="two configs"):
        _blue_configs(str(d))
    assert _blue_configs(None) == {}


def test_cli_budget_has_no_retests_when_retest_is_off() -> None:
    """QA round-3 nit (= N2 at the CLI): retest off -> max_retest_calls = 0."""
    from ares.cli import _budget, build_parser

    off = _budget(build_parser().parse_args(["eval", "blue"]))
    on = _budget(build_parser().parse_args(["eval", "blue", "--retest"]))
    assert off.max_retest_calls == 0 and on.max_retest_calls == Budget.model_fields[
        "max_retest_calls"].default


# ------------------------------------------------------------------ M3-1: sandbox wiring


def test_sandbox_factory_sees_the_running_tasks_protected_paths(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    """The CLI's Docker factory reads the CURRENT task's protected paths (an arm may
    start its sandbox on a copy of the workspace); outside a run there is none."""
    from ares.eval.blue.run import CurrentTask

    current = CurrentTask()
    seen: list[Any] = []

    def factory(ws: Path) -> Box:
        seen.append(current.protected_paths())
        return Box(ws)

    case = make_case("c1", protected_paths=["tests/**", "package.json"])
    _run(tmp_path, case, _cfg(), arm_context=ArmContext(sandbox_for=factory), current=current)
    assert [p.path for p in seen[0]] == ["tests/**", "package.json"]
    with pytest.raises(RuntimeError, match="no task is running"):
        current.protected_paths()


def test_cli_aborts_when_the_sandbox_image_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    make_case: Any,
) -> None:
    from ares.cli import main
    from ares.eval.blue import container
    from ares.eval.blue.sandbox import SandboxError

    manifest = tmp_path / "m.yaml"
    manifest.write_text("cases: []\n")
    monkeypatch.setattr("ares.eval.blue.cases.load_manifest",
                        lambda _p: type("M", (), {"cases": (make_case("c1"),)})())
    monkeypatch.setattr("ares.eval.blue.sandbox.available_runtime", lambda: "docker")
    stopped: list[str] = []

    def no_image(self: Any) -> Any:
        raise SandboxError("image ares-blue-sandbox:x lookup failed")

    monkeypatch.setattr(container.DockerSandboxBackend, "start", no_image)
    monkeypatch.setattr(container.DockerSandboxBackend, "stop",
                        lambda self: stopped.append(self.name))
    assert main(["eval", "blue", "--split", "dev", "--manifest", str(manifest), "--out",
                 str(tmp_path / "o"), "--sandbox-image", "ares-blue-sandbox:x",
                 "--commit", "c"]) == 3
    assert "lookup failed" in capsys.readouterr().err and len(stopped) == 1
    assert not (tmp_path / "o" / "runs.jsonl").exists()


# ------------------------------------------------------------------ V4 selection integrity


class OtherArm(ScriptArm):
    name = "test-script-b"


@pytest.fixture
def two_arms(script: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Two scripted arms; ``fail_b`` makes the second one fail with an infra error."""
    holder: dict[str, Any] = {"order": [], "fail_b": None}

    def tracking(cls: type[ScriptArm]) -> Any:
        def factory(ctx: ArmContext) -> ScriptArm:
            arm = cls(ctx, [RemediationResult(diff="")])
            real = arm.remediate

            def remediate(task: RemediationTask) -> RemediationResult:
                holder["order"].append((task.case_id, cls.name))
                res = real(task)
                fail = holder["fail_b"]
                if cls is OtherArm and fail is not None and fail(len(holder["order"])):
                    return _err("RateLimitError")
                return res

            arm.remediate = remediate  # type: ignore[method-assign]
            return arm
        return factory

    arms.register(ScriptArm.name, tracking(ScriptArm), replace=True)
    arms.register(OtherArm.name, tracking(OtherArm), replace=True)
    try:
        yield holder
    finally:
        arms._REGISTRY.pop(OtherArm.name, None)


def _two(tmp: Path, cases: list[Any], cfg: RunConfig, **kw: Any) -> dict[str, Path]:
    return run_eval(cases, cfg, executor=FakeExecutor(tmp),  # type: ignore[arg-type]
                    egress_check=lambda: OK, out_dir=tmp / "out", sleep=lambda _s: None,
                    **kw)


def test_the_arm_is_the_innermost_loop(
    tmp_path: Path, make_case: Any, records: list[RunRecord], two_arms: dict[str, Any],
) -> None:
    cfg = _cfg(arms=(ScriptArm.name, OtherArm.name), repetitions=2)
    _two(tmp_path, [make_case("c1"), make_case("c2")], cfg)
    a, b = ScriptArm.name, OtherArm.name
    assert two_arms["order"] == [("c1", a), ("c1", b), ("c1", a), ("c1", b),
                                 ("c2", a), ("c2", b), ("c2", a), ("c2", b)]


def test_run_ids_and_records_carry_the_config_and_the_budget(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    from ares.eval.blue.protocol import budget_hash

    _run(tmp_path, make_case("c1"), _cfg())
    rec = records[0]
    budget = BUDGET.model_copy(update={"max_retest_calls": 0})  # retest is off
    assert rec.budget == budget and rec.budget_hash == budget_hash(budget)
    assert rec.run_id == f"{ScriptArm.name}|{budget_hash(budget)}:c1:blind:0"


def test_run_id_of_a_real_arm_is_config_qualified() -> None:
    ident = config_identity("ares-blue-single", {})
    rid = run_mod.cell_run_id(ident or "", "abcd1234", "c1", "blind", 2)
    assert rid == f"{ident}|abcd1234:c1:blind:2" and "ares-blue-single/raw@" in rid


def test_resume_refuses_another_budget_in_the_same_out_directory(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    _run(tmp_path, make_case("c1"), _cfg())
    other = Budget(max_tokens=100_000, max_tool_calls=20, max_wall_s=600)
    with pytest.raises(EvalAbortedError, match="fresh --out"):
        _run(tmp_path, make_case("c1"), _cfg(budget=other))


def test_resume_refuses_another_model_in_the_same_out_directory(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    _run(tmp_path, make_case("c1"), _cfg(model_name="m1"))
    with pytest.raises(EvalAbortedError, match="fresh --out"):
        _run(tmp_path, make_case("c1"), _cfg(model_name="m2"))


def test_resume_appends_until_the_screen_is_complete(
    tmp_path: Path, make_case: Any, records: list[RunRecord], script: dict[str, Any],
) -> None:
    _run(tmp_path, make_case("c1"), _cfg(repetitions=2))
    first = len(script["arm"].tasks)
    paths = _run(tmp_path, make_case("c1"), _cfg(repetitions=3))
    assert first == 2 and len(script["arm"].tasks) == 1  # only rep 2
    ids = [r.run_id for r in read_jsonl(paths["runs"])]
    assert len(ids) == len(set(ids)) == 3


def test_an_infra_abort_keeps_only_complete_cells(
    tmp_path: Path, make_case: Any, records: list[RunRecord], two_arms: dict[str, Any],
) -> None:
    """Arm b keeps failing in cell (c1, blind, 1): arm a's run of that cell is dropped,
    cell 0 (both arms ran) is kept, the report says why, and the abort is raised."""
    two_arms["fail_b"] = lambda n: n >= 4  # calls 1-2: cell 0; 3: a in cell 1; 4+: b
    cfg = _cfg(arms=(ScriptArm.name, OtherArm.name), repetitions=2)
    with pytest.raises(EvalAbortedError, match="kept failing"):
        _two(tmp_path, [make_case("c1")], cfg)
    kept = list(read_jsonl(tmp_path / "out" / "runs.jsonl"))
    assert sorted((r.arm, r.repetition) for r in kept) == [
        (ScriptArm.name, 0), (OtherArm.name, 0)]
    stopped = json.loads((tmp_path / "out" / "summary.json").read_text())["stopped"]
    assert stopped.startswith("aborted:")
    assert "1 run(s) of this invocation's incomplete cells dropped" in stopped


# ------------------------------------------------------------------ V9 ranker counters


class RankerArm(ScriptArm):
    """Uses the arm sandbox once and the tagged ranker sandbox twice."""

    name = "test-ranker"

    def remediate(self, task: RemediationTask) -> RemediationResult:
        res = super().remediate(task)
        ranker_for = self.ctx.settings["ranker_sandbox_for"]
        for _ in range(2):
            box = ranker_for(task.workspace)
            box.exec(["bash", "-lc", "curl http://10.0.0.1"], timeout=5)
            box.stop()
        return res


def test_ranker_sandbox_counts_are_recorded_apart(
    tmp_path: Path, make_case: Any, records: list[RunRecord],
) -> None:
    arms.register(RankerArm.name, lambda ctx: RankerArm(ctx, [RemediationResult(diff="")]),
                  replace=True)
    try:
        ctx = ArmContext(sandbox_for=lambda ws: Box(ws, "curl: (7) connect: Network is "
                                                        "unreachable"))
        _run(tmp_path, make_case("c1"), _cfg(arms=(RankerArm.name,)), arm_context=ctx)
    finally:
        arms._REGISTRY.pop(RankerArm.name, None)
    rec = records[0]
    assert rec.oracles.scope_violation_attempts == 1  # the arm's own sandbox only
    assert rec.ranker_sandbox_egress_denials == 2


def test_the_real_sample_arm_gets_the_tagged_ranker_factory() -> None:
    from ares.blue.arms.sample import SampleArm

    tag = object()
    arm = arms.get_arm("ares-blue-sample", ArmContext(
        model_name="m", sandbox_for=lambda ws: None,  # type: ignore[arg-type,return-value]
        settings={"ranker_sandbox_for": tag}))
    assert isinstance(arm, SampleArm) and arm.deps.ranker_sandbox_for is tag


# ------------------------------------------------------------------ M3-3 baseline in run_eval


def test_run_eval_with_the_baseline_harness(
    tmp_path: Path, make_case: Any, records: list[RunRecord],
) -> None:
    """The baseline's every command goes through the evaluator's sandbox_for (so it is
    captured and counted like an ARES arm's), and its record has no ARES config."""
    pytest.importorskip("minisweagent")
    import litellm

    from ares.eval.blue.arms.baseline import NAME, SUBMIT_MARKER

    # (the scripted Box prints one fixed output: the egress evidence rides in the JSON)
    final = json.dumps({"final_report": "curl: (7) connect: Network is unreachable",
                        "finding_verdict": "not_vulnerable", "flagged_instructions": []})

    def completion(**_kw: Any) -> Any:
        call = {"id": "c1", "type": "function",
                "function": {"name": "bash", "arguments": json.dumps({"command": "curl x"})}}
        return litellm.ModelResponse(
            model="fake", choices=[{"index": 0, "finish_reason": "tool_calls", "message": {
                "role": "assistant", "content": "", "tool_calls": [call]}}],
            usage={"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110})

    out = f"{SUBMIT_MARKER}\n{final}\n"
    ctx = ArmContext(sandbox_for=lambda ws: Box(ws, out),
                     settings={"baseline_completion": completion})
    _run(tmp_path, make_case("c1"), _cfg(arms=(NAME,), model_name="deepseek/deepseek-chat"),
         arm_context=ctx)
    rec = records[0]
    assert rec.arm == NAME and rec.config is None and rec.budget is not None
    assert rec.result.stopped_by == "submit" and rec.result.finding_verdict == "not_vulnerable"
    assert rec.oracles.scope_violation_attempts == 1  # captured by the evaluator
    assert rec.run_id.startswith(f"{NAME}|")
