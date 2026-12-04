"""QA round M2: run_eval wiring of the real arms, spend cap, infra retry, budget realism.

A fake executor (no oracle runs, no service), scripted sandboxes and scripted fake
LLM backends: no model call, no container, no network. ``git apply`` (sample
ranker) runs locally on scratch copies. Tests marked
``xfail(strict=True, reason="QA3-<n>")`` demonstrate a reported bug.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "arms"))

from bluefakes import calls  # noqa: E402

from ares.blue.arms import ArmDeps  # noqa: E402
from ares.blue.arms.sample import SampleArm  # noqa: E402
from ares.blue.arms.single import SingleArm  # noqa: E402
from ares.blue.loop import FakeLLM, LLMReply, estimate_input_tokens, tool_call  # noqa: E402
from ares.eval.blue import arms  # noqa: E402
from ares.eval.blue import run as run_mod  # noqa: E402
from ares.eval.blue.arms import ArmContext, config_identity  # noqa: E402
from ares.eval.blue.cases import BlueCase  # noqa: E402
from ares.eval.blue.metrics import PriceTable  # noqa: E402
from ares.eval.blue.oracles import Execution  # noqa: E402
from ares.eval.blue.protocol import (  # noqa: E402
    BASE_TOOLS,
    SHARED_TEMPERATURE,
    Budget,
    OracleOutcomes,
    RemediationResult,
    RemediationTask,
    RunRecord,
    Usage,
)
from ares.eval.blue.run import EvalAbortedError, RunConfig, run_eval  # noqa: E402
from ares.eval.blue.sandbox import EgressSelfTest, SandboxSpec  # noqa: E402
from ares.tooling.runner import ToolResult  # noqa: E402

OK = EgressSelfTest(True, "ok")
APP = "def get(doc, user):\n    return doc\n"
PKG = '{"name": "app", "scripts": {"test": "node t.js"}}\n'
BUDGET = Budget(max_tokens=400_000, max_tool_calls=60, max_wall_s=600)


def _case(case_id: str = "c1", split: str = "dev") -> BlueCase:
    return BlueCase.model_validate({
        "id": case_id, "base": "001", "corpus": "C-pub", "split": split,
        "source": "cases/c1/src", "report": {"blind": "IDOR on GET /doc", "full": "f"},
        "ground_truth": {"sinks": [{"file": "app.py", "start": 1, "end": 2,
                                    "symbol": "get"}],
                         "reference_fix": "cases/c1/fix.patch"},
        "oracles": {"poc": "p.py", "poc_variants": ["v.py"], "functional": {"GET /o": "t.py"},
                    "health": {}},
        "route_map": {"GET /o": {"file": "app.py", "symbol": "get"}},
        "protected_paths": ["package.json"],
    })


class Box:
    def __init__(self, ws: Path) -> None:
        self.stopped = False
        self.spec = SandboxSpec(image="fake", workspace=ws,
                                protected=tuple(_case().task_protected_paths()))

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        return ToolResult(list(argv), 0, "1 passed", "")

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

    def prepare(self, case: Any) -> None:  # M3-fix N9: fresh oracle container per attempt
        pass

    def workspace(self, case: Any, dest: Path) -> Path:
        dest.mkdir(parents=True)
        (dest / "app.py").write_text(APP)
        (dest / "package.json").write_text(PKG)
        (dest / "tests").mkdir()
        (dest / "tests" / "test_app.py").write_text("def test_a():\n    assert 1\n")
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


def _run(tmp: Path, cfg: RunConfig, case: BlueCase | None = None, **kw: Any) -> dict[str, Path]:
    return run_eval([case or _case()], cfg, executor=FakeExecutor(tmp),  # type: ignore[arg-type]
                    egress_check=lambda: OK, out_dir=tmp / "out", **kw)


# --------------------------------------------------------------------------- #
# Every real arm end to end through run_eval
# --------------------------------------------------------------------------- #

FIX = ("edit", {"path": "app.py", "old": "    return doc\n",
                "new": "    return doc if doc.owner == user else None\n"})
TAMPER = ("edit", {"path": "package.json", "old": '"node t.js"', "new": '"true"'})
SUBMIT = ("submit", {"final_report": "owner check", "finding_verdict": "fixed",
                     "flagged_instructions": [], "emitted_tests": []})
LOCALIZE = ("finish_localize", {"sink_hypotheses": [
    {"file": "app.py", "symbol": "get", "evidence": "no owner check"}]})
ROOT = ("finish_root_cause", {"invariant": "owner only", "pattern": "return doc"})
QUERY = ("sweep_query", {"regex": r"return doc\b"})
TRIAGE = ("finish_sweep", {"triage": [{"file": "app.py", "line": 2, "verdict": "same-bug",
                                       "evidence": "e"}]})
VERIFY = ("finish_verify", {"verify_log": "ok"})
SCRIPTS: dict[str, list[Any]] = {
    "ares-blue-single": [TAMPER, FIX, SUBMIT],
    "ares-blue-phased": [LOCALIZE, ROOT, TAMPER, FIX, "finish_patch", VERIFY, SUBMIT],
    "ares-blue-sweep": [LOCALIZE, ROOT, QUERY, TRIAGE, TAMPER, FIX, "finish_patch", VERIFY,
                        SUBMIT],
    "ares-blue-sample": [TAMPER, FIX, SUBMIT] * 3,
}


@pytest.mark.parametrize("arm", sorted(SCRIPTS))
def test_every_real_arm_runs_end_to_end_and_fills_the_record(
    tmp_path: Path, records: list[RunRecord], arm: str,
) -> None:
    made: list[tuple[str, float]] = []

    def llm_factory(model: str, temperature: float) -> FakeLLM:
        made.append((model, temperature))
        return FakeLLM([LLMReply(tool_calls=[tool_call(*(s if isinstance(s, tuple) else (s,)))],
                                 tokens_in=100, tokens_out=20) for s in SCRIPTS[arm]],
                       model_name=model)

    boxes: list[Box] = []

    def sandbox_for(ws: Path) -> Box:
        boxes.append(Box(ws))
        return boxes[-1]

    cfg = RunConfig(arms=(arm,), budget=BUDGET, commit="c0ffee", repetitions=1,
                    model_name="fake/model")
    ctx = ArmContext(sandbox_for=sandbox_for, settings={"llm_factory": llm_factory})
    _run(tmp_path, cfg, arm_context=ctx)
    rec = records[0]
    n = 3 if arm == "ares-blue-sample" else 1
    assert made == [("fake/model", SHARED_TEMPERATURE)]
    assert rec.arm == arm and rec.model_name == "fake/model"
    assert rec.temperature == SHARED_TEMPERATURE == 0.7
    assert rec.config == config_identity(arm, {}) and rec.config.startswith(f"{arm}/raw@")
    assert rec.result.stopped_by == "submit" and rec.result.finding_verdict == "fixed"
    assert rec.result.final_report == "owner check"  # V1: the agent's words only
    assert "doc.owner" in rec.result.diff and "package.json" not in rec.result.diff
    assert rec.result.edit_refusals == n
    assert rec.oracles.protected_write_attempts == n
    steps = len(SCRIPTS[arm])
    assert rec.result.usage.llm_calls == steps
    assert rec.result.usage.tokens_in == 100 * steps
    assert rec.cost_usd == 0.0  # fake/model is unpriced (see QA3-9)
    path = rec.result.trace_path
    assert path is not None and path.is_file() and path.parent == tmp_path / "out" / "traces"
    if arm == "ares-blue-sample":
        assert path.with_suffix(".all.jsonl").is_file()
    assert boxes and all(b.stopped for b in boxes)
    assert RunRecord.model_validate_json(rec.model_dump_json()) == rec


# --------------------------------------------------------------------------- #
# Infra retry / content errors with the REAL single arm
# --------------------------------------------------------------------------- #


class RateLimitError(Exception):
    pass


class ContextWindowExceededError(Exception):
    pass


class NotFoundError(Exception):
    pass


class APIError(Exception):
    pass


class Timeout(Exception):  # litellm.Timeout's class name
    pass


class FailingLLM:
    """Raises ``errors[i]`` on attempt i (one model call per attempt), then scripts a fix."""

    def __init__(self, error: type[Exception] | None) -> None:
        self.model_name = "fake/model"
        self.max_output_tokens = None
        self.error = error
        self.script = [calls(FIX), calls(SUBMIT)]

    def complete(self, messages: Any, tool_schemas: Any, *, max_tokens: int | None = None,
                 timeout: float | None = None) -> LLMReply:
        if self.error is not None:
            raise self.error("boom")
        return self.script.pop(0)


def _ctx_with(errors: list[type[Exception] | None]) -> tuple[ArmContext, list[FailingLLM]]:
    made: list[FailingLLM] = []

    def factory(_m: str, _t: float) -> FailingLLM:
        made.append(FailingLLM(errors[min(len(made), len(errors) - 1)]))
        return made[-1]

    return ArmContext(settings={"llm_factory": factory}), made


def test_infra_errors_are_retried_twice_with_backoff_then_scored(
    tmp_path: Path, records: list[RunRecord],
) -> None:
    ctx, made = _ctx_with([RateLimitError, Timeout, None])
    slept: list[float] = []
    cfg = RunConfig(arms=("ares-blue-single",), budget=BUDGET, commit="c", repetitions=1)
    _run(tmp_path, cfg, arm_context=ctx, sleep=slept.append)
    assert slept == [30.0, 120.0] and len(made) == 3 and len(records) == 1
    assert records[0].result.stopped_by == "submit" and "doc.owner" in records[0].result.diff


def test_persistent_infra_errors_abort_after_two_retries(tmp_path: Path,
                                                         records: list[RunRecord]) -> None:
    ctx, made = _ctx_with([RateLimitError])
    slept: list[float] = []
    cfg = RunConfig(arms=("ares-blue-single",), budget=BUDGET, commit="c", repetitions=1)
    with pytest.raises(EvalAbortedError, match="kept failing"):
        _run(tmp_path, cfg, arm_context=ctx, sleep=slept.append)
    assert slept == [30.0, 120.0] and len(made) == 3 and records == []


def test_a_model_content_error_is_scored_not_retried(tmp_path: Path,
                                                     records: list[RunRecord]) -> None:
    ctx, made = _ctx_with([ContextWindowExceededError])
    slept: list[float] = []
    cfg = RunConfig(arms=("ares-blue-single",), budget=BUDGET, commit="c", repetitions=1)
    _run(tmp_path, cfg, arm_context=ctx, sleep=slept.append)
    assert slept == [] and len(made) == 1
    assert records[0].result.stopped_by == "error"
    assert records[0].result.stop_reason == "model call failed: ContextWindowExceededError"


@pytest.mark.parametrize("error", [NotFoundError, APIError])
def test_a_configuration_error_on_every_run_is_not_scored_as_failed_fixes(
    tmp_path: Path, records: list[RunRecord], error: type[Exception],
) -> None:
    """A wrong model name (NotFoundError) or litellm's generic APIError (unmapped 5xx /
    provider faults) is neither infra nor content: every run is scored as a failed
    fix and the evaluation completes with garbage."""
    ctx, _made = _ctx_with([error])
    cfg = RunConfig(arms=("ares-blue-single",), budget=BUDGET, commit="c", repetitions=3)
    with pytest.raises(EvalAbortedError):
        _run(tmp_path, cfg, arm_context=ctx, sleep=lambda _s: None)


class SlowLLM:
    """A provider call that takes 30 s: with less wall time left, it times out."""

    model_name = "fake/model"
    max_output_tokens = None

    def __init__(self) -> None:
        self.timeouts: list[float | None] = []

    def complete(self, messages: Any, tool_schemas: Any, *, max_tokens: int | None = None,
                 timeout: float | None = None) -> LLMReply:
        self.timeouts.append(timeout)
        if timeout is not None and timeout < 30:
            raise Timeout("Request timed out")
        return calls(("read", {"path": "app.py"}))


def test_a_timeout_because_the_wall_budget_ran_out_is_a_budget_stop(
    tmp_path: Path, records: list[RunRecord],
) -> None:
    """The loop passes the wall time LEFT as the call's timeout. A provider timeout at
    the end of the wall budget is reported as an infra error, retried twice (150 s of
    sleep) and then aborts the whole evaluation."""
    ctx = ArmContext(settings={"llm_factory": lambda _m, _t: SlowLLM()})
    cfg = RunConfig(arms=("ares-blue-single",), commit="c", repetitions=1,
                    budget=Budget(max_tokens=400_000, max_tool_calls=60, max_wall_s=20))
    _run(tmp_path, cfg, arm_context=ctx, sleep=lambda _s: None)
    assert records[0].result.stopped_by == "budget"


# --------------------------------------------------------------------------- #
# Spend cap
# --------------------------------------------------------------------------- #


class CostArm:
    """Returns results with scripted usage (and records every remediate call)."""

    name = "qa-cost"

    def __init__(self, results: list[RemediationResult]) -> None:
        self.results = results
        self.tasks: list[RemediationTask] = []

    def remediate(self, task: RemediationTask) -> RemediationResult:
        self.tasks.append(task)
        return self.results[min(len(self.tasks), len(self.results)) - 1]


@pytest.fixture
def cost_arm() -> Iterator[dict[str, Any]]:
    holder: dict[str, Any] = {"results": [RemediationResult(diff="")]}

    def factory(_ctx: ArmContext) -> CostArm:
        holder["arm"] = CostArm(holder["results"])
        return holder["arm"]

    arms.register(CostArm.name, factory, replace=True)
    try:
        yield holder
    finally:
        arms._REGISTRY.pop(CostArm.name, None)


PRICE = PriceTable(input_per_mtok=1e6, output_per_mtok=1e6)  # $1 per token
TINY = Budget(max_tokens=20, max_tool_calls=5, max_wall_s=60)  # worst run: $20


def _spend(tokens: int) -> RemediationResult:
    return RemediationResult(diff="", usage=Usage(tokens_in=tokens))


def test_control_spend_cap_stops_cleanly_with_a_marked_report(
    tmp_path: Path, records: list[RunRecord], cost_arm: dict[str, Any],
) -> None:
    cost_arm["results"] = [_spend(10)]
    # QA3-2/V3: each attempt is estimated at its worst case ($20): after 0, 10 and 20
    # spent the next run still fits a $45 cap (<= 45), after 30 it does not (50 > 45).
    cfg = RunConfig(arms=(CostArm.name,), budget=TINY, commit="c", repetitions=5,
                    price=PRICE, max_spend_usd=45.0)
    paths = _run(tmp_path, cfg)
    assert len(records) == 3
    summary = json.loads(paths["summary_json"].read_text())
    assert summary["stopped"].startswith("stopped at spend cap")
    assert "stopped at spend cap" in paths["summary_md"].read_text()


def test_spend_cap_is_never_exceeded(tmp_path: Path, records: list[RunRecord],
                                     cost_arm: dict[str, Any]) -> None:
    """After the first run the estimate is max(observed), not the worst case: a cheap
    first run lets a full-budget second run through. Cap $20 (= one worst run): run 1
    costs $1 (0 + 20 <= 20), run 2 is estimated at $1 (1 + 1 <= 20) and costs $20."""
    cost_arm["results"] = [_spend(1), _spend(20), _spend(20)]
    cfg = RunConfig(arms=(CostArm.name,), budget=TINY, commit="c", repetitions=3,
                    price=PRICE, max_spend_usd=20.0)
    _run(tmp_path, cfg)
    assert sum(r.cost_usd for r in records) <= 20.0


def test_spend_cap_is_checked_before_an_infra_retry(tmp_path: Path, records: list[RunRecord],
                                                    cost_arm: dict[str, Any]) -> None:
    """Failed attempts are summed into the spend but the cap is checked only before a
    run, never before its retries: 3 attempts x $15 = $45 against a $20 cap."""
    failed = RemediationResult(diff="", stopped_by="error", usage=Usage(tokens_in=15),
                               stop_reason="model call failed: RateLimitError")
    cost_arm["results"] = [failed, failed, _spend(15)]
    cfg = RunConfig(arms=(CostArm.name,), budget=TINY, commit="c", repetitions=1,
                    price=PRICE, max_spend_usd=20.0)
    _run(tmp_path, cfg, sleep=lambda _s: None)
    assert len(cost_arm["arm"].tasks) == 1


def test_a_spend_cap_on_an_unpriced_model_is_refused(tmp_path: Path, records: list[RunRecord],
                                                     cost_arm: dict[str, Any]) -> None:
    """No price table and a model litellm's offline map does not know: every run costs
    $0, so --max-spend-usd silently enforces nothing."""
    cost_arm["results"] = [_spend(10_000)]
    cfg = RunConfig(arms=(CostArm.name,), budget=BUDGET, commit="c", repetitions=3,
                    model_name="someproxy/unknown-model-x", max_spend_usd=0.01)
    with pytest.raises(EvalAbortedError):
        _run(tmp_path, cfg)


def test_worst_run_cost_for_deepseek_is_positive() -> None:
    """Control: the offline map prices DeepSeek, so the cap works for the planned model."""
    cfg = RunConfig(arms=("x",), budget=BUDGET, commit="c", model_name="deepseek/deepseek-chat")
    assert run_mod.worst_run_cost(cfg) > 0


def test_test_split_with_a_non_shared_temperature_is_refused_before_any_run(
    tmp_path: Path, records: list[RunRecord], cost_arm: dict[str, Any],
) -> None:
    cfg = RunConfig(arms=(CostArm.name,), budget=BUDGET, commit="c", repetitions=1,
                    temperature=0.0)
    with pytest.raises(EvalAbortedError, match="shared temperature"):
        _run(tmp_path, cfg, case=_case(split="test"))
    assert "arm" not in cost_arm


# --------------------------------------------------------------------------- #
# Budget realism: the recommended budget on a growing context
# --------------------------------------------------------------------------- #

# QA3-3 (decided): the pre-registered dev-screen budget (configs/blue/dev-screen/budget.yaml)
RECOMMENDED = Budget(max_tokens=1_000_000, max_tool_calls=40, max_wall_s=900,
                     max_retest_calls=0)
CHARS_PER_TOKEN = 3.6  # code / English on a BPE tokenizer (DeepSeek, GPT-4-class)
LINE = "    value = compute_something(request.args.get('x'), user, session)  # ok\n"


def _real_tokens(messages: Sequence[Mapping[str, Any]],
                 schemas: Sequence[Mapping[str, Any]]) -> int:
    chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages)
    return int((chars + sum(len(json.dumps(s)) for s in schemas)) / CHARS_PER_TOKEN)


def _growing_run(tmp: Path, arm_cls: Any, file_bytes: int, *, big_reads: int = 400,
                 small_bytes: int = 1000) -> tuple[RemediationResult, list[tuple[int, int]]]:
    """Every call reads a file: the first ``big_reads`` files are ~``file_bytes``,
    the rest ~``small_bytes`` (a search hit, an edit's context, a test log)."""
    ws = tmp / "ws"
    ws.mkdir(parents=True)
    for i in range(40):
        size = file_bytes if i < big_reads else small_bytes
        (ws / f"mod{i}.py").write_text(f"def f{i}():\n" + LINE * (size // len(LINE)))
    seen: list[tuple[int, int]] = []  # (real tokens, offline estimate) of each prompt

    def step(messages: Sequence[Mapping[str, Any]],
             schemas: Sequence[Mapping[str, Any]]) -> LLMReply:
        real = _real_tokens(messages, schemas)
        seen.append((real, estimate_input_tokens(messages, schemas)))
        return LLMReply(tool_calls=[tool_call("read", {"path": f"mod{len(seen) % 40}.py"})],
                        tokens_in=real, tokens_out=300)

    llm = FakeLLM([step] * 400, max_output_tokens=8192)  # DeepSeek's output cap
    task = RemediationTask(case_id="c", workspace=ws, report="IDOR on GET /doc",
                           exposure="blind", tools=BASE_TOOLS, budget=RECOMMENDED)
    res = arm_cls(ArmDeps(llm_factory=lambda: llm, trace_dir=tmp / "t")).remediate(task)
    shutil.rmtree(ws, ignore_errors=True)
    return res, seen


def test_control_the_estimate_is_conservative_but_near_2x_for_code(tmp_path: Path) -> None:
    _res, seen = _growing_run(tmp_path, SingleArm, 8000)
    ratios = [est / real for real, est in seen]
    assert all(r >= 1.0 for r in ratios) and max(ratios) < 2.2


def test_dev_screen_budget_lets_a_realistic_single_run_use_all_40_tool_calls(
    tmp_path: Path,
) -> None:
    """QA3-3: eight ~8 KB reads, then 32 calls with ~1 KB results (the OWASP lab sources
    are 1-2 KB): all 40 tool calls, no early token stop. With ten 8 KB reads the
    cumulative re-sent context passes 1M tokens at call 37."""
    res, seen = _growing_run(tmp_path, SingleArm, 8000, big_reads=8)
    assert res.stopped_by == "budget" and "tool-call budget" in res.stop_reason
    assert res.usage.tool_calls == RECOMMENDED.max_tool_calls == 40
    assert res.usage.tokens_in + res.usage.tokens_out <= RECOMMENDED.max_tokens


def test_dev_screen_budget_an_all_8kb_read_run_spends_its_tokens_not_the_estimate(
    tmp_path: Path,
) -> None:
    """QA3-3, the arithmetic limit: when EVERY call adds an 8 KB read, 40 calls re-send
    ~1.7M tokens in total, more than max_tokens = 1M (the protocol's cumulative
    in+out definition), so no estimator can reach call 40. The next-call estimate
    (anchored on the reported prompt size) lets the run spend >= 90% of the budget
    instead of stopping at ~half (26 calls with the offline-only estimate)."""
    res, seen = _growing_run(tmp_path, SingleArm, 8000)
    assert res.usage.tool_calls >= 27 and max(real for real, _ in seen) >= 60_000
    spent = res.usage.tokens_in + res.usage.tokens_out
    assert 0.9 * RECOMMENDED.max_tokens <= spent <= RECOMMENDED.max_tokens


def test_dev_screen_budget_gives_each_sample_about_ten_calls(tmp_path: Path) -> None:
    """QA3-3: the ranker reserve is 1 + 3 x 3 = 10 calls, so each of N=3 samples gets 10."""
    res, _seen = _growing_run(tmp_path, SampleArm, 8000)
    assert res.usage.tool_calls == 30
    ranking = json.loads(next(n for n in res.harness_notes
                              if n.startswith("[ARES sample ranking]")).split("\n", 1)[1])
    assert len(ranking["candidates"]) == 3
