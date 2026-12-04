"""The evaluator-side recorder of the v2 study (task 4.2): limit kinds, the time split, the
cost-ceiling watch, the sidecar, and the unchanged run-record schema. Fakes only."""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "blue"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "blue" / "arms"))

from armkit import FIX, SUBMIT, make_task  # noqa: E402
from bluefakes import FakeClock, calls  # noqa: E402
from test_run_wiring import OK, Box, FakeExecutor, _run  # noqa: E402, F401

from ares.blue.errors import classify  # noqa: E402
from ares.blue.loop import FakeLLM, LLMReply  # noqa: E402
from ares.eval.blue import arms  # noqa: E402
from ares.eval.blue import run as run_mod  # noqa: E402
from ares.eval.blue.arms import ArmContext, get_arm  # noqa: E402
from ares.eval.blue.cases import REPO_ROOT  # noqa: E402
from ares.eval.blue.protocol import (  # noqa: E402
    Budget,
    RemediationResult,
    RemediationTask,
    RunRecord,
    Usage,
)
from ares.eval.blue.run import RunConfig, infra_failure  # noqa: E402
from ares.eval.blue.v2_limits import derive_limit_kind, limit_fractions  # noqa: E402
from ares.eval.blue.v2_runstats import (  # noqa: E402
    RUNSTATS_FILE,
    CostCeilingReached,
    RunStatsConfig,
    RunStatsRecorder,
    disagreements,
    limit_shares,
    load_runstats_config,
    read_sidecar,
)

STUDY = Budget(max_tokens=1_700_000, max_tool_calls=300, max_wall_s=1800, max_retest_calls=0)
SNAPSHOT = REPO_ROOT / "tests" / "blue" / "fixtures" / "protocol_schema_snapshot.json"


def per_token(usage: Usage) -> float:
    return (usage.tokens_in + usage.tokens_out) * 1e-5  # 100k tokens = 1 USD


def recorder(tmp: Path, ceiling: float | None = None, clock: FakeClock | None = None
             ) -> RunStatsRecorder:
    return RunStatsRecorder(RunStatsConfig(max_cost_usd=ceiling), per_token,
                            tmp / RUNSTATS_FILE, clock or FakeClock())


# --- the limit kind -------------------------------------------------------------------


@pytest.mark.parametrize("usage,kw,want", [
    (Usage(tool_calls=300), {}, "calls"),
    (Usage(tokens_in=1_000_000, tokens_out=700_000), {}, "tokens"),
    (Usage(wall_s=1800.0), {}, "time"),
    (Usage(wall_s=2100.0, tool_calls=10), {}, "time"),
    (Usage(tool_calls=5, wall_s=5.0), {"cost_usd": 0.5, "max_cost_usd": 0.5}, "cost"),
    (Usage(tool_calls=5), {"cost_ceiling_hit": True}, "cost"),
    (Usage(tool_calls=5, wall_s=5.0), {}, None),
    (Usage(tool_calls=300), {"submitted": True}, None),  # submitting on the last call
])
def test_each_limit_kind_is_derived_from_usage(usage: Usage, kw: dict[str, Any],
                                               want: str | None) -> None:
    kw = {"submitted": False, **kw}
    assert derive_limit_kind(usage, STUDY, **kw) == want


def test_a_flagged_stop_below_every_limit_names_the_nearest_dimension() -> None:
    near = Usage(tokens_in=1_690_000, tokens_out=0, tool_calls=40, wall_s=100.0)
    assert derive_limit_kind(near, STUDY, submitted=False, flagged=True) == "tokens"
    assert derive_limit_kind(near, STUDY, submitted=False, flagged=False) is None
    both = Usage(tool_calls=300, tokens_in=1_700_000)
    assert derive_limit_kind(both, STUDY, submitted=False) == "calls"  # tie order: calls first


def test_fractions_have_cost_only_when_both_figures_are_given() -> None:
    f = limit_fractions(Usage(tool_calls=150, wall_s=900.0), STUDY)
    assert f == {"calls": 0.5, "tokens": 0.0, "time": 0.5}
    assert limit_fractions(Usage(), STUDY, cost_usd=0.25, max_cost_usd=0.5)["cost"] == 0.5


# --- the time split -------------------------------------------------------------------


def test_the_time_split_attributes_model_tool_and_other_seconds(tmp_path: Path) -> None:
    clock = FakeClock()
    rec = recorder(tmp_path, clock=clock)
    box = SimpleNamespace(spec="spec", exec=lambda argv, timeout: (clock.advance(7.0), 0)[1],
                          log_lines=lambda: [], stop=lambda: None)

    class Inner:
        model_name = "fake/x"
        max_output_tokens = 1234

        def complete(self, messages: Any, schemas: Any, *, max_tokens: Any = None,
                     timeout: Any = None) -> LLMReply:
            clock.advance(5.0)
            return LLMReply(text="hi", tokens_in=1000, tokens_out=100, tokens_cached=400)

    ctx = rec.instrument(ArmContext(sandbox_for=lambda ws: box,  # type: ignore[arg-type,return-value]
                                    settings={"llm_factory": lambda m, t: Inner()}))
    with rec.measure() as run:
        llm = ctx.settings["llm_factory"]("m", 0.7)
        llm.complete([], [])
        llm.complete([], [])
        sandbox = ctx.sandbox_for(Path("/ws"))  # type: ignore[misc]
        sandbox.exec(["bash", "-lc", "true"], timeout=1.0)
        clock.advance(3.0)  # the graph build, the diff...: other
    result = RemediationResult(diff="", usage=Usage(llm_calls=2, tool_calls=1, wall_s=20.0),
                               stopped_by="submit")
    stats = rec.finish(run, result, STUDY)
    assert (stats["model_s"], stats["tool_s"], stats["other_s"], stats["wall_s"]) == (
        10.0, 7.0, 3.0, 20.0)
    assert (stats["model_calls"], stats["tokens_in"], stats["tokens_cached"]) == (2, 2000, 800)
    assert stats["cost_usd"] == pytest.approx(0.022) and stats["limit_kind"] is None
    assert llm.max_output_tokens == 1234 and llm.model_name == "fake/x"  # passthrough
    assert sandbox.spec == "spec"


def test_an_arm_whose_client_was_not_metered_has_null_time_fields(tmp_path: Path) -> None:
    rec = recorder(tmp_path)
    with rec.measure() as run:
        pass
    result = RemediationResult(diff="", usage=Usage(llm_calls=4), stopped_by="submit")
    stats = rec.finish(run, result, STUDY)
    assert stats["model_s"] is None and stats["tool_s"] is None and stats["other_s"] is None


# --- the cost ceiling -----------------------------------------------------------------


def test_the_cost_ceiling_ends_a_run_as_cost_and_the_held_diff_is_delivered(
        tmp_path: Path) -> None:
    rec = recorder(tmp_path, ceiling=0.5)
    task, _ = make_task(tmp_path, budget=STUDY)
    tokens = 30_000  # 0.30 USD per reply at 1e-5 per token
    replies = [LLMReply(tool_calls=calls(FIX).tool_calls, tokens_in=tokens, tokens_out=0),
               LLMReply(tool_calls=calls(("read", {"path": "app.py"})).tool_calls,
                        tokens_in=tokens, tokens_out=0),
               calls(SUBMIT)]
    llm = FakeLLM(replies)
    ctx = rec.instrument(ArmContext(model_name="fake/x",
                                    settings={"llm_factory": lambda m, t: llm,
                                              "trace_dir": tmp_path / "tr"}))
    arm = get_arm("ares-blue-single", ctx)
    with rec.measure() as run:
        result = arm.remediate(task)
    assert llm.remaining == 1  # the third call was refused before it reached the model
    assert result.stopped_by == "error" and "CostCeilingReached" in result.stop_reason
    assert result.error_kind == "content" and "doc.owner" in result.diff
    assert result.finding_verdict is None and result.final_report == ""
    assert not infra_failure(result)  # never retried, never a configuration abort
    stats = rec.finish(run, result, task.budget)
    assert stats["limit_kind"] == "cost" and stats["cost_ceiling_hit"] is True
    assert stats["cost_usd"] == pytest.approx(0.6) and stats["disagreement"] == ""


def test_the_error_type_is_content_so_the_run_is_scored_not_retried() -> None:
    err = classify(CostCeilingReached("x"))
    assert (err.kind, err.type_name) == ("content", "CostCeilingReached")


def test_no_ceiling_means_no_refusal(tmp_path: Path) -> None:
    rec = recorder(tmp_path, ceiling=None)
    llm = rec.instrument(ArmContext(settings={"llm_factory": lambda m, t: FakeLLM(
        [LLMReply(text="x", tokens_in=10**7, tokens_out=0)] * 3)})).settings["llm_factory"](
            "m", 0.7)
    with rec.measure() as run:
        for _ in range(3):
            llm.complete([], [])
    assert run.cost_usd == pytest.approx(300.0) and not run.cost_ceiling_hit


def test_the_baseline_completion_is_wrapped_through_its_injection_point(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rec = recorder(tmp_path, ceiling=0.2)
    seen: list[dict[str, Any]] = []

    def fake_completion(**kw: Any) -> Any:
        seen.append(kw)
        usage = SimpleNamespace(prompt_tokens=15_000, completion_tokens=0,
                                prompt_tokens_details=SimpleNamespace(cached_tokens=100))
        return SimpleNamespace(usage=usage)

    ctx = rec.instrument(ArmContext(model_name="m",
                                    settings={"baseline_completion": fake_completion}))
    wrapped = ctx.settings["baseline_completion"]
    with rec.measure() as run:
        wrapped(model="m", messages=[{"role": "user", "content": "x"}], tools=[])
        wrapped(model="m", messages=[], tools=[])
        with pytest.raises(CostCeilingReached):
            wrapped(model="m", messages=[], tools=[])
    assert len(seen) == 2 and seen[0]["model"] == "m"  # arguments pass through untouched
    assert run.cost_usd == pytest.approx(0.3) and run.cost_ceiling_hit and run.model_calls == 2
    # the baseline arm is built with the wrapper, and the pinned module is untouched
    arm = get_arm("baseline-harness", ctx)
    assert arm.completion is wrapped  # type: ignore[attr-defined]
    pins = json.loads((REPO_ROOT / "configs/blue/v2/frozen-pins.json").read_text())
    path = REPO_ROOT / "src/ares/eval/blue/arms/baseline.py"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == pins["baseline-harness"][
        "module_sha256"]


def test_the_default_baseline_inner_is_litellm_completion(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import litellm

    got: list[Any] = []
    monkeypatch.setattr(litellm, "completion", lambda *a, **k: (got.append((a, k)),
                                                                 SimpleNamespace(usage=None))[1])
    rec = recorder(tmp_path)
    wrapped = rec.instrument(ArmContext()).settings["baseline_completion"]
    with rec.measure() as run:
        wrapped(model="m", messages=[])
    assert got == [((), {"model": "m", "messages": []})] and run.model_calls == 1


# --- the sidecar ----------------------------------------------------------------------


def test_the_sidecar_is_written_keyed_by_run_id_and_read_back(tmp_path: Path) -> None:
    rec = recorder(tmp_path)
    rec.append("run-a", "arm-1", {"limit_kind": "time", "disagreement": ""})
    rec.append("run-b", "arm-2", {"limit_kind": None, "disagreement": "x"})
    rec.append("run-a", "arm-1", {"limit_kind": "calls", "disagreement": ""})  # last wins
    rows = read_sidecar(tmp_path / RUNSTATS_FILE)
    assert set(rows) == {"run-a", "run-b"} and rows["run-a"]["limit_kind"] == "calls"
    assert disagreements(rows.values()) == [("run-b", "arm-2", "x")]
    assert limit_shares(rows.values())["arm-1"].by_kind == {"calls": 1}
    assert read_sidecar(tmp_path / "missing.jsonl") == {}


def test_a_disagreement_between_the_arm_flag_and_usage_is_listed(tmp_path: Path) -> None:
    rec = recorder(tmp_path)
    with rec.measure() as run:
        pass
    flagged = RemediationResult(diff="", usage=Usage(tool_calls=3), budget_exhausted=True,
                                stopped_by="budget")
    assert "within every limit" in rec.finish(run, flagged, STUDY)["disagreement"]
    silent = RemediationResult(diff="", usage=Usage(tool_calls=300), stopped_by="no_tool")
    assert "did not flag" in rec.finish(run, silent, STUDY)["disagreement"]
    agree = RemediationResult(diff="", usage=Usage(tool_calls=300), budget_exhausted=True,
                              stopped_by="budget")
    assert rec.finish(run, agree, STUDY)["disagreement"] == ""
    # the loop stops just short of a token cap when the next prompt would not fit: near is fine
    near = RemediationResult(diff="", usage=Usage(tokens_in=1_500_000), budget_exhausted=True,
                             stopped_by="budget")
    assert rec.finish(run, near, STUDY)["disagreement"] == ""
    far = RemediationResult(diff="", usage=Usage(tokens_in=500_000), budget_exhausted=True,
                            stopped_by="budget")
    assert "within every limit" in rec.finish(run, far, STUDY)["disagreement"]


@pytest.fixture
def records(monkeypatch: pytest.MonkeyPatch) -> list[RunRecord]:
    out: list[RunRecord] = []
    real = run_mod.write_report
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cases: (list(cases), {}))
    monkeypatch.setattr(run_mod, "write_report", lambda d, recs, inp: (out.extend(recs),
                                                                       real(d, recs, inp))[1])
    return out


class MeteredScriptArm:
    """An arm that uses the evaluator's sandbox and model client, like a real one."""

    def __init__(self, name: str, ctx: ArmContext, budget_stop: bool = False) -> None:
        self.name, self.ctx, self.budget_stop = name, ctx, budget_stop

    def remediate(self, task: RemediationTask) -> RemediationResult:
        box = self.ctx.sandbox_for(task.workspace)  # type: ignore[misc]
        box.exec(["bash", "-lc", "true"], timeout=5)
        box.stop()
        llm = self.ctx.settings["llm_factory"](self.ctx.model_name, self.ctx.temperature)
        llm.complete([], [])
        return RemediationResult(
            diff="", usage=Usage(llm_calls=1, tool_calls=2, tokens_in=500, wall_s=1.0),
            budget_exhausted=self.budget_stop, stopped_by="budget" if self.budget_stop
            else "submit")


def test_run_eval_writes_a_sidecar_row_per_run_for_every_arm(
        tmp_path: Path, make_case: Any, records: list[RunRecord]) -> None:
    names = ("v2-fake-a", "v2-fake-b")
    for name in names:
        arms.register(name, lambda ctx, n=name: MeteredScriptArm(n, ctx), replace=True)
    try:
        ctx = ArmContext(sandbox_for=lambda ws: Box(ws), settings={
            "llm_factory": lambda m, t: FakeLLM([LLMReply(text="x", tokens_in=500)])})
        cfg = RunConfig(arms=names, budget=STUDY, commit="c0ffee", repetitions=2,
                        runstats=RunStatsConfig(max_cost_usd=0.5))
        _run(tmp_path, make_case("c1"), cfg, arm_context=ctx)
    finally:
        for name in names:
            arms._REGISTRY.pop(name, None)
    rows = read_sidecar(tmp_path / "out" / RUNSTATS_FILE)
    assert len(rows) == len(records) == 4
    assert {r["arm"] for r in rows.values()} == set(names)
    assert set(rows) == {r.run_id for r in records}
    for row in rows.values():
        assert row["model_calls"] == 1 and row["model_s"] is not None
        assert row["tool_s"] is not None and row["other_s"] >= 0 and row["limit_kind"] is None


def test_without_runstats_nothing_is_wrapped_or_written(
        tmp_path: Path, make_case: Any, records: list[RunRecord]) -> None:
    arms.register("v2-fake-c", lambda ctx: MeteredScriptArm("v2-fake-c", ctx), replace=True)
    try:
        ctx = ArmContext(sandbox_for=lambda ws: Box(ws), settings={
            "llm_factory": lambda m, t: FakeLLM([LLMReply(text="x", tokens_in=500)])})
        _run(tmp_path, make_case("c1"), RunConfig(arms=("v2-fake-c",), budget=STUDY,
                                                  commit="c0ffee", repetitions=1),
             arm_context=ctx)
    finally:
        arms._REGISTRY.pop("v2-fake-c", None)
    assert not (tmp_path / "out" / RUNSTATS_FILE).exists() and len(records) == 1


def test_a_budget_stop_the_arm_flagged_shows_in_the_sidecar(
        tmp_path: Path, make_case: Any, records: list[RunRecord]) -> None:
    arms.register("v2-fake-d", lambda ctx: MeteredScriptArm("v2-fake-d", ctx, True),
                  replace=True)
    try:
        ctx = ArmContext(sandbox_for=lambda ws: Box(ws), settings={
            "llm_factory": lambda m, t: FakeLLM([LLMReply(text="x", tokens_in=500)])})
        cfg = RunConfig(arms=("v2-fake-d",), budget=STUDY, commit="c0ffee", repetitions=1,
                        runstats=RunStatsConfig())
        _run(tmp_path, make_case("c1"), cfg, arm_context=ctx)
    finally:
        arms._REGISTRY.pop("v2-fake-d", None)
    (row,) = read_sidecar(tmp_path / "out" / RUNSTATS_FILE).values()
    assert row["arm_flagged_budget"] is True and row["limit_kind"] == "calls"  # the nearest
    assert "within every limit" in row["disagreement"]  # flagged, though usage is far below


# --- the schemas are unchanged --------------------------------------------------------


def test_the_run_record_and_result_schemas_are_unchanged() -> None:
    snap = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    for model in (RunRecord, RemediationResult, RemediationTask, Budget):
        text = json.dumps(model.model_json_schema(), sort_keys=True, separators=(",", ":"))
        assert hashlib.sha256(text.encode()).hexdigest() == snap[model.__name__]["schema_sha256"]
    assert "runstats" not in RunRecord.model_fields and "limit_kind" not in RunRecord.model_fields


def _unused(_: Iterable[Sequence[str]]) -> None:  # keeps the imports above honest
    return None


# --- the sidecar for all five arms of the study --------------------------------------

FIVE = ("baseline-harness", "ares-blue", "ares-blue-sweep", "ares-blue-v2", "ares-blue-v2-sweep")


def _five_arm_context(name: str, tmp: Path, rec: RunStatsRecorder) -> tuple[ArmContext, Any]:
    """A metered context for ``name`` with a scripted model: three replies without a tool call
    end an ARES arm; the baseline submits through its one bash tool."""
    import test_arm_baseline as tb


    def sandbox_for(ws: Path) -> Any:
        from ares.eval.blue.sandbox import SandboxSpec

        class Box(tb.BashBox):
            spec = SandboxSpec(image="fake", workspace=ws)

        return Box(ws)

    settings: dict[str, Any] = {"trace_dir": tmp / "traces"}
    if name == "baseline-harness":
        settings["baseline_completion"] = tb.Script([tb._response("done", [tb.SUBMIT_CMD])])
    else:
        replies = [LLMReply(text="thinking", tokens_in=700, tokens_out=40, tokens_cached=300)] * 3
        settings["llm_factory"] = lambda model, temperature: FakeLLM(list(replies))
    ctx = ArmContext(model_name="fake/x", sandbox_for=sandbox_for, settings=settings)
    return rec.instrument(ctx), ctx


@pytest.mark.parametrize("name", FIVE)
def test_the_sidecar_has_a_row_for_every_arm_of_the_study(tmp_path: Path, name: str) -> None:
    pytest.importorskip("minisweagent")
    arms.register_champion()  # another test module may have replaced the registry
    rec = recorder(tmp_path, ceiling=0.5, clock=__import__("time").monotonic)  # type: ignore[arg-type]
    ctx, _plain = _five_arm_context(name, tmp_path, rec)
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "app.py").write_text("def get(doc, user):\n    return doc\n")
    task = RemediationTask(case_id="c1", workspace=ws, report="IDOR on GET /doc/{id}",
                           exposure="blind", budget=STUDY)
    arm = get_arm(name, ctx)
    with rec.measure() as run:
        result = arm.remediate(task)
    stats = rec.finish(run, result, task.budget)
    rec.append(f"{name}|run", name, stats)
    row = read_sidecar(tmp_path / RUNSTATS_FILE)[f"{name}|run"]
    assert row["arm"] == name and row["model_calls"] >= 1 and row["model_s"] is not None
    assert row["tokens_in"] > 0 and row["cost_usd"] > 0 and row["tool_s"] is not None
    assert row["other_s"] >= 0 and row["limit_kind"] is None and row["cost_ceiling_hit"] is False
    assert row["wall_s"] >= row["model_s"]
    if name == "baseline-harness":
        assert result.stopped_by == "submit"
    else:
        assert result.stopped_by == "no_tool"


# --- the ceilings file (the CLI's --runstats) --------------------------------------------


def test_the_study_ceilings_file_loads() -> None:
    cfg = load_runstats_config(REPO_ROOT / "configs" / "blue" / "v2-study" / "ceilings.yaml")
    assert cfg == RunStatsConfig(max_cost_usd=0.5)


@pytest.mark.parametrize("body", [
    "max_cost_usd: 0\n", "max_cost_usd: -1\n", "max_cost_usd: cheap\n", "max_cost_usd: true\n",
    "max_cost_usd: .nan\n", "max_cost_usd: 0.5\nmax_calls: 3\n", "{}\n", "- 0.5\n", ": :\n"])
def test_a_bad_ceilings_file_is_refused(tmp_path: Path, body: str) -> None:
    f = tmp_path / "ceilings.yaml"
    f.write_text(body)
    with pytest.raises(ValueError, match="invalid ceilings file"):
        load_runstats_config(f)


def test_a_missing_ceilings_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="invalid ceilings file"):
        load_runstats_config(tmp_path / "absent.yaml")
