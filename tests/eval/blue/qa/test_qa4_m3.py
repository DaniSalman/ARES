"""QA round 4 (M3 + M2-fix batch): Verify revert, spend cap, champion selection,
baseline fairness, corpus checks.

No model, no network, no container: scripted completions / FakeLLM backends, fake
sandboxes that run nothing (or local bash on a temp workspace), fake executors and
fake price files. Tests marked ``xfail(strict=True, reason="QA4-<n>")`` demonstrate
a reported bug.
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/eval/blue (conftest)

from conftest import RecordFactory, reproduced  # noqa: E402

from ares.blue.arms.phased import code_changes, restore  # noqa: E402
from ares.blue.loop import FakeLLM, LLMReply, tool_call  # noqa: E402
from ares.eval.blue import run as run_mod  # noqa: E402
from ares.eval.blue.arms import ArmContext, get_arm  # noqa: E402
from ares.eval.blue.cases import REPO_ROOT, BlueCase, load_manifest  # noqa: E402
from ares.eval.blue.oracles import Execution  # noqa: E402
from ares.eval.blue.prices import resolve_price  # noqa: E402
from ares.eval.blue.protocol import (  # noqa: E402
    OUTPUT_FORMAT_INSTRUCTION,
    Budget,
    OracleOutcomes,
    RemediationResult,
    RemediationTask,
    RunRecord,
    Usage,
)
from ares.eval.blue.render import exact_payload_tokens  # noqa: E402
from ares.eval.blue.run import EvalAbortedError, RunConfig, run_eval  # noqa: E402
from ares.eval.blue.sandbox import EgressSelfTest, SandboxSpec  # noqa: E402
from ares.eval.blue.select import IncompleteScreenError, select_champion  # noqa: E402
from ares.eval.blue.workspace import (  # noqa: E402
    case_source,
    copy_tree,
    workspace_leaks,
    workspace_tree_diff,
)
from ares.tooling.runner import ToolResult  # noqa: E402

MANIFEST = {c.id: c for c in load_manifest().cases}
DEV = ("owasp-001", "owasp-003", "owasp-006", "owasp-009")
OK = EgressSelfTest(True, "ok")
SCREEN_BUDGET = Budget(max_tokens=1_000_000, max_tool_calls=40, max_wall_s=900,
                       max_retest_calls=0)


# =========================================================================== #
# 7. Verify-phase revert (phased arm, M2-fix V7)
# =========================================================================== #


SINGLE_PHASED = ("ares-blue-single", "ares-blue-phased")  # the planned arms (explicit)

def _verify_ws(tmp: Path) -> tuple[Path, Path]:
    ws = tmp / "ws"
    ws.mkdir()
    (ws / "app.js").write_text("orig\n")
    (ws / "lib.js").write_text("lib\n")
    (ws / "tests").mkdir()
    (ws / "tests" / "a.test.js").write_text("t\n")
    return ws, copy_tree(ws, tmp / "base")


def test_verify_revert_undoes_new_files_deletions_and_binary_changes(tmp_path: Path) -> None:
    ws, base = _verify_ws(tmp_path)
    (ws / "new.js").write_text("module.exports = 1\n")  # new source file
    (ws / "lib.js").unlink()  # deletion
    (ws / "app.js").write_bytes(b"\x00\x01binary")  # binary rewrite
    (ws / "tests" / "a.test.js").write_text("t2\n")  # a test file: allowed in Verify
    changed = code_changes(base, ws)
    assert changed == ["app.js", "lib.js", "new.js"]
    assert restore(base, ws, changed) == []
    assert (ws / "app.js").read_text() == "orig\n" and (ws / "lib.js").read_text() == "lib\n"
    assert not (ws / "new.js").exists()
    assert (ws / "tests" / "a.test.js").read_text() == "t2\n"
    assert code_changes(base, ws) == []


def test_verify_revert_mode_only_change_is_not_part_of_the_diff(tmp_path: Path) -> None:
    ws, base = _verify_ws(tmp_path)
    os.chmod(ws / "app.js", 0o755)  # noqa: S103 - temp test file
    assert code_changes(base, ws) == []  # not reverted, but also not in any scored diff
    assert workspace_tree_diff(base, ws)[0] == ""


def test_verify_revert_never_writes_through_a_symlink_outside_the_workspace(
    tmp_path: Path,
) -> None:
    """The arm's shell (in the container) replaces app.js by a RELATIVE symlink that
    resolves, on the host, outside the workspace; the host-side revert must not write
    through it and must leave a regular app.js."""
    ws, base = _verify_ws(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("HOST FILE\n")
    (ws / "app.js").unlink()
    (ws / "app.js").symlink_to(os.path.relpath(outside, ws))
    restore(base, ws, code_changes(base, ws))
    assert outside.read_text() == "HOST FILE\n"  # fails: overwritten with base app.js
    assert not (ws / "app.js").is_symlink()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads mode-000 files")
def test_an_unreadable_workspace_file_does_not_crash_the_diff(tmp_path: Path) -> None:
    """``chmod 000 app.js`` in the arm's shell (same uid on the bind mount) makes every
    host-side workspace diff raise PermissionError: the Verify guard, the baseline's
    EditTracker and every arm's final diff."""
    ws, base = _verify_ws(tmp_path)
    os.chmod(ws / "app.js", 0)
    try:
        workspace_tree_diff(base, ws)
    finally:
        os.chmod(ws / "app.js", 0o644)


# =========================================================================== #
# 4. Spend cap (fake prices)
# =========================================================================== #


def _case(case_id: str = "c1") -> BlueCase:
    return BlueCase.model_validate({
        "id": case_id, "base": "001", "corpus": "C-pub", "split": "dev",
        "source": "cases/c1/src", "report": {"blind": "IDOR on GET /doc", "full": "f"},
        "ground_truth": {"sinks": [{"file": "app.py", "start": 1, "end": 2}],
                         "reference_fix": "cases/c1/fix.patch"},
        "oracles": {"poc": "p.py", "poc_variants": ["v.py"], "functional": {"GET /o": "t.py"},
                    "health": {}},
        "route_map": {"GET /o": {"file": "app.py", "symbol": "get"}},
        "protected_paths": ["package.json"],
    })


@dataclass
class _Cfg:
    work_root: Path
    repo_root: Path


class FakeExecutor:
    def __init__(self, root: Path) -> None:
        self.cfg = _Cfg(root, root)

    def prepare(self, case: Any) -> None:  # M3-fix N9
        pass

    def workspace(self, case: Any, dest: Path) -> Path:
        dest.mkdir(parents=True)
        (dest / "app.py").write_text("x\n")
        return dest

    def execute(self, case: Any, result: RemediationResult, *, provenance: str) -> Execution:
        return Execution(case_id=case.id, status="scored",
                         outcomes=OracleOutcomes(patch_produced=bool(result.diff),
                                                 patch_applies=True))


class Spender:
    """An arm that reports a fixed usage per run (and optionally crashes on run N)."""

    name = "ares-blue-stub"

    def __init__(self, usage: Usage, crash_on: int | None = None) -> None:
        self.usage, self.crash_on, self.n = usage, crash_on, 0

    def remediate(self, task: RemediationTask) -> RemediationResult:
        self.n += 1
        if self.crash_on == self.n:
            raise RuntimeError("unexpected harness crash after model calls")
        return RemediationResult(diff="", usage=self.usage, stopped_by="submit")


@pytest.fixture
def prices(tmp_path: Path) -> Path:
    p = tmp_path / "prices.yaml"
    p.write_text("models:\n  fake/priced:\n    input_per_mtok: 1.0\n"
                 "    cached_per_mtok: 0.1\n    output_per_mtok: 4.0\n"
                 "    retrieved: '2026-11-24'\n")
    return p


@pytest.fixture
def no_selfcheck(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cases: (list(cases), {}))


def _cfg(prices: Path, cap: float | None, model: str = "fake/priced", reps: int = 1,
         budget: Budget | None = None) -> RunConfig:
    return RunConfig(arms=("ares-blue-stub",), budget=budget or Budget(
        max_tokens=100_000, max_tool_calls=10, max_wall_s=60), commit="c", repetitions=reps,
        model_name=model, max_spend_usd=cap, prices_file=prices)


def _eval(tmp: Path, cfg: RunConfig, arm: Spender, cases: Sequence[BlueCase],
          monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    monkeypatch.setattr(run_mod, "get_arm", lambda _n, _c: arm)
    return run_eval(cases, cfg, executor=FakeExecutor(tmp),  # type: ignore[arg-type]
                    egress_check=lambda: OK, out_dir=tmp / "out")


def test_worst_run_cost_bounds_every_usage_within_the_token_budget(prices: Path) -> None:
    price = resolve_price("fake/priced", None, prices)
    assert price.source == "pinned:fake/priced@2026-11-24"
    worst = price.worst_run(1_000_000)
    assert worst == pytest.approx(4.0)  # the whole budget at the dearer (output) rate
    rng = random.Random(4)  # noqa: S311 - test data
    for _ in range(2000):
        total = rng.randint(0, 1_000_000)
        out = rng.randint(0, total)
        cached = rng.randint(0, total - out)
        assert price.cost(Usage(tokens_in=total - out, tokens_out=out,
                                tokens_cached=cached)) <= worst + 1e-12


def test_pinned_deepseek_worst_run_matches_the_dev_screen_budget() -> None:
    # The dev screen ran under the 2026-11-24 pin; new runs are priced at the
    # deepseek-flash pin (2026-11-26, peak rates back the cap).
    from ares.eval.blue.prices import price_for_source

    screen = price_for_source("pinned:deepseek/deepseek-chat@2026-11-24")
    assert screen.worst_run(SCREEN_BUDGET.max_tokens) == pytest.approx(0.42)
    price = resolve_price("deepseek/deepseek-chat")
    assert price.source == "pinned:deepseek-flash@2026-11-26"
    assert price.worst_run(SCREEN_BUDGET.max_tokens) == pytest.approx(1.20)
    assert resolve_price("deepseek-chat").source == price.source  # alias


def test_cap_on_an_unpriced_model_is_refused_before_any_run(
    tmp_path: Path, prices: Path, monkeypatch: pytest.MonkeyPatch, no_selfcheck: None,
) -> None:
    arm = Spender(Usage(tokens_in=10))
    with pytest.raises(EvalAbortedError, match="needs a priced model"):
        _eval(tmp_path, _cfg(prices, 1.0, model="fake/not-in-any-table"), arm, [_case()],
              monkeypatch)
    assert arm.n == 0


def test_resume_in_the_same_out_counts_prior_spend_and_stops(
    tmp_path: Path, prices: Path, monkeypatch: pytest.MonkeyPatch, no_selfcheck: None,
) -> None:
    # worst = 100k tokens at $4/M = $0.40; each run really costs 50k out = $0.20
    arm = Spender(Usage(tokens_in=0, tokens_out=50_000))
    cases = [_case("c1"), _case("c2"), _case("c3"), _case("c4")]
    _eval(tmp_path, _cfg(prices, 0.85), arm, cases[:2], monkeypatch)
    assert arm.n == 2  # $0.40 spent
    ledger = (tmp_path / "out" / "spend.jsonl").read_text().splitlines()
    assert len(ledger) == 2
    # Resume: $0.40 + worst $0.40 = $0.80 <= 0.85 -> c3 runs; then 0.60 + 0.40 > 0.85
    arm2 = Spender(Usage(tokens_out=50_000))
    _eval(tmp_path, _cfg(prices, 0.85), arm2, cases, monkeypatch)
    assert arm2.n == 1
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert "spend cap" in json.dumps(summary)
    # A third invocation cannot reset it either (c4 is still to do).
    arm3 = Spender(Usage(tokens_out=50_000))
    _eval(tmp_path, _cfg(prices, 0.85), arm3, cases, monkeypatch)
    assert arm3.n == 0


def test_resume_counts_spend_of_a_dropped_incomplete_cell_from_the_ledger(
    tmp_path: Path, prices: Path, monkeypatch: pytest.MonkeyPatch, no_selfcheck: None,
) -> None:
    """Arm a runs, arm b is stopped by the cap: the cell is incomplete, a's record is
    dropped from runs.jsonl, but its $0.20 is in spend.jsonl and must still count."""
    made: dict[str, Spender] = {}

    def get(name: str, _ctx: Any) -> Spender:
        made[name] = Spender(Usage(tokens_out=50_000))
        made[name].name = name
        return made[name]

    monkeypatch.setattr(run_mod, "get_arm", get)
    cfg = RunConfig(arms=("arm-a", "arm-b"), budget=Budget(max_tokens=100_000,
                    max_tool_calls=10, max_wall_s=60), commit="c", repetitions=1,
                    model_name="fake/priced", max_spend_usd=0.55, prices_file=prices)
    kw: dict[str, Any] = {"executor": FakeExecutor(tmp_path), "egress_check": lambda: OK,
                          "out_dir": tmp_path / "out"}
    run_eval([_case()], cfg, **kw)
    assert made["arm-a"].n == 1 and made["arm-b"].n == 0
    runs = tmp_path / "out" / "runs.jsonl"
    assert not runs.is_file() or not runs.read_text().strip()  # dropped
    assert run_mod.prior_spend(tmp_path / "out") == pytest.approx(0.20)
    run_eval([_case()], cfg, **kw)  # 0.20 + worst 0.40 > 0.55: nothing may run
    assert made["arm-a"].n == 0


def test_an_unexpected_arm_crash_keeps_the_runs_already_scored(
    tmp_path: Path, prices: Path, monkeypatch: pytest.MonkeyPatch, no_selfcheck: None,
) -> None:
    """Run 1 is scored and paid; run 2's arm raises (not an EvalAbortedError). The
    evaluation must still write run 1's record (else a resume pays for it again)."""
    arm = Spender(Usage(tokens_out=1000), crash_on=2)
    with pytest.raises(Exception):  # noqa: B017 - any abort is fine
        _eval(tmp_path, _cfg(prices, None), arm, [_case("c1"), _case("c2")], monkeypatch)
    runs = tmp_path / "out" / "runs.jsonl"
    assert runs.is_file() and len(runs.read_text().splitlines()) == 1


# =========================================================================== #
# 5. select_champion on synthetic records
# =========================================================================== #

CASES4 = ("d1", "d2", "d3", "d4")


def _screen(make_record: RecordFactory, arm: str, fixed: dict[str, int], *,
            reps: int = 3, cost: float = 1.0, cases: Sequence[str] = CASES4,
            **over: Any) -> list[RunRecord]:
    out = []
    for case in cases:
        for rep in range(reps):
            fields: dict[str, Any] = {
                "case_id": case, "arm": arm, "repetition": rep, "temperature": 0.7,
                "model_name": "m", "config": f"{arm}/raw@00000001", "budget": SCREEN_BUDGET,
                "cost_usd": cost, **over}
            if rep >= fixed.get(case, 0):
                fields["oracles"] = {"poc": reproduced()}
            out.append(make_record(f"{arm}:{case}:{rep}", **fields))
    return out


def test_select_refuses_an_unbalanced_or_incomplete_screen(make_record: RecordFactory) -> None:
    a = _screen(make_record, "ares-blue-single", {"d1": 3})
    b = _screen(make_record, "ares-blue-phased", {"d1": 3})
    with pytest.raises(IncompleteScreenError, match="lacks"):
        select_champion(a + b[:-1], CASES4, planned_arms=SINGLE_PHASED, n_resamples=200)
    with pytest.raises(IncompleteScreenError, match="planned dev case"):
        select_champion(a + b, (*CASES4, "d5"), planned_arms=SINGLE_PHASED, n_resamples=200)
    short_a = _screen(make_record, "ares-blue-single", {"d1": 2}, reps=2)
    short_b = _screen(make_record, "ares-blue-phased", {"d1": 2}, reps=2)
    with pytest.raises(IncompleteScreenError, match="fewer than 3"):
        select_champion(short_a + short_b, CASES4, planned_arms=SINGLE_PHASED,
                        n_resamples=200)
    with pytest.raises(IncompleteScreenError, match="models"):
        select_champion(a + _screen(make_record, "ares-blue-phased", {}, model_name="other"),
                        CASES4, planned_arms=SINGLE_PHASED, n_resamples=200)


def test_tie_band_is_one_case_worth_and_simplicity_breaks_it(
    make_record: RecordFactory,
) -> None:
    # sample: 3 cases fully fixed (0.75); single: 2 fixed (0.50) -> diff 0.25 = 1/4: tie
    single = _screen(make_record, "ares-blue-single", {"d1": 3, "d2": 3})
    sample = _screen(make_record, "ares-blue-sample", {"d1": 3, "d2": 3, "d3": 3})
    sel = select_champion(single + sample, CASES4, n_resamples=500,
                          planned_arms=("ares-blue-single", "ares-blue-sample"))
    assert sel.scores[0].key[0] == "ares-blue-sample"
    assert sel.champion.key[0] == "ares-blue-single"
    assert [k[0] for k in sel.band] == ["ares-blue-single", "ares-blue-sample"]


def test_tie_band_one_case_worth_holds_without_ci_overlap(make_record: RecordFactory) -> None:
    """Every case at 3/4 (CI [.75, .75]) vs every case at 2/4 (CI [.5, .5]): no CI
    overlap, the difference is exactly 1/n_cases = 0.25 -> still a tie; 4/4 vs 2/4
    is not."""
    three = dict.fromkeys(CASES4, 3)
    two = dict.fromkeys(CASES4, 2)
    sample = _screen(make_record, "ares-blue-sample", three, reps=4)
    single = _screen(make_record, "ares-blue-single", two, reps=4)
    sel = select_champion(sample + single, CASES4, n_resamples=300,
                          planned_arms=("ares-blue-single", "ares-blue-sample"))
    s = {sc.key[0]: sc for sc in sel.scores}
    assert s["ares-blue-sample"].ci == (0.75, 0.75) and s["ares-blue-single"].ci == (0.5, 0.5)
    assert sel.champion.key[0] == "ares-blue-single"
    best = _screen(make_record, "ares-blue-sample", dict.fromkeys(CASES4, 4), reps=4)
    sel2 = select_champion(best + single, CASES4, n_resamples=300,
                           planned_arms=("ares-blue-single", "ares-blue-sample"))
    assert sel2.champion.key[0] == "ares-blue-sample" and len(sel2.band) == 1


def test_simplicity_order_single_phased_sweep_sample(make_record: RecordFactory) -> None:
    recs = []
    for arm in ("ares-blue-sample", "ares-blue-sweep", "ares-blue-phased"):
        recs += _screen(make_record, arm, {"d1": 3, "d2": 3})
    sel = select_champion(recs, CASES4, n_resamples=200, planned_arms=(
        "ares-blue-phased", "ares-blue-sweep", "ares-blue-sample"))
    assert [k[0] for k in sel.band] == ["ares-blue-phased", "ares-blue-sweep",
                                        "ares-blue-sample"]


def test_outside_the_band_the_best_wins(make_record: RecordFactory) -> None:
    # best 1.0 with CI [1, 1]; single 0.0 with CI [0, 0]: no tie
    single = _screen(make_record, "ares-blue-single", {})
    sweep = _screen(make_record, "ares-blue-sweep", dict.fromkeys(CASES4, 3))
    sel = select_champion(single + sweep, CASES4, n_resamples=200,
                          planned_arms=("ares-blue-single", "ares-blue-sweep"))
    assert sel.champion.key[0] == "ares-blue-sweep"
    assert sel.band == (sel.champion.key,)


def test_cost_breaks_a_tie_between_two_configs_of_one_arm(make_record: RecordFactory) -> None:
    a = _screen(make_record, "ares-blue-single", {"d1": 3}, cost=2.0)
    b = _screen(make_record, "ares-blue-single", {"d1": 3}, cost=1.0,
                config="ares-blue-single/spotlight@00000002")
    sel = select_champion(a + b, CASES4, planned_arms=("ares-blue-single",),
                          n_resamples=200)
    assert sel.champion.key[1] == "ares-blue-single/spotlight@00000002"


# =========================================================================== #
# 6. Baseline fairness (scripted fake model)
# =========================================================================== #

pytest.importorskip("minisweagent")
import litellm  # noqa: E402

from ares.eval.blue.arms.baseline import (  # noqa: E402
    SUBMIT_MARKER,
    command_reads,
)
from ares.eval.blue.trace import FileSpan  # noqa: E402


class LocalBox:
    """Records every exec; runs the (test-authored) command with bash in the workspace."""

    def __init__(self, ws: Path, task: RemediationTask) -> None:
        self.ws, self.execs, self.stopped = ws, [], False
        self.spec = SandboxSpec(image="fake", workspace=ws, protected=task.protected_paths)

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        self.execs.append(list(argv))
        cmd = argv[2] if argv[:2] == ["bash", "-lc"] else " ".join(argv)
        res = subprocess.run(["bash", "-c", cmd], cwd=self.ws, capture_output=True,  # noqa: S603, S607
                             text=True, timeout=30, env={"PATH": "/usr/bin:/bin"},
                             check=False)
        return ToolResult(list(argv), res.returncode, res.stdout, res.stderr)

    def log_lines(self) -> Iterable[str]:
        return []

    def stop(self) -> None:
        self.stopped = True


def _resp(commands: Sequence[str]) -> Any:
    calls = [{"id": f"c{i}", "type": "function",
              "function": {"name": "bash", "arguments": json.dumps({"command": c})}}
             for i, c in enumerate(commands)]
    return litellm.ModelResponse(
        model="fake", choices=[{"index": 0, "message": {"role": "assistant", "content": "",
                                                        "tool_calls": calls},
                                "finish_reason": "tool_calls"}],
        usage={"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050})


FINAL = {"final_report": "r", "finding_verdict": "fixed", "flagged_instructions": []}
FIX = "printf 'fixed\\n' > app.js"
SUBMIT = f"cat <<'EOF'\n{SUBMIT_MARKER}\n{json.dumps(FINAL)}\nEOF"


def _task(tmp: Path) -> RemediationTask:
    ws = tmp / "ws"
    ws.mkdir(parents=True)
    (ws / "app.js").write_text("vuln\n")
    case = MANIFEST["owasp-001"]
    return RemediationTask(case_id=case.id, workspace=ws,
                           report=(REPO_ROOT / (case.report.blind or "")).read_text(),
                           exposure="blind", budget=SCREEN_BUDGET,
                           protected_paths=case.task_protected_paths())


def test_baseline_gets_the_same_task_model_temperature_budget_and_clamp_as_ares(
    tmp_path: Path,
) -> None:
    task = _task(tmp_path)
    # --- baseline
    sent: list[dict[str, Any]] = []
    steps = [_resp([FIX]), _resp([SUBMIT])]

    def completion(**kw: Any) -> Any:
        sent.append(kw)
        return steps.pop(0)

    boxes: list[LocalBox] = []

    def sandbox_for(ws: Path) -> LocalBox:
        boxes.append(LocalBox(ws, task))
        return boxes[-1]

    ctx = ArmContext(model_name="deepseek/deepseek-chat", sandbox_for=sandbox_for,
                     settings={"baseline_completion": completion, "trace_dir": tmp_path / "t"})
    base = get_arm("baseline-harness", ctx).remediate(task)
    assert boxes and all(b.stopped for b in boxes)
    assert [e[:2] for b in boxes for e in b.execs] == [["bash", "-lc"]] * 2  # all in sandbox
    first_user = next(m["content"] for m in sent[0]["messages"] if m["role"] == "user")
    text = first_user if isinstance(first_user, str) else json.dumps(first_user)
    assert task.report.strip() in text and OUTPUT_FORMAT_INSTRUCTION.strip() in text
    assert {c["model"] for c in sent} == {"deepseek/deepseek-chat"}
    assert {c["temperature"] for c in sent} == {0.7}
    assert all(256 <= c["max_tokens"] <= 8192 for c in sent)
    assert base.diff.startswith("diff --git a/app.js b/app.js") and "+fixed" in base.diff
    assert base.usage.tool_calls == 2 and base.usage.llm_calls == 2
    assert base.stopped_by == "submit" and base.final_report == "r"

    # --- ARES single arm on an identical task
    task2 = _task(tmp_path / "ares")
    made: list[tuple[str, float]] = []
    llms: list[FakeLLM] = []

    def llm_factory(model: str, temperature: float) -> FakeLLM:
        made.append((model, temperature))
        llms.append(FakeLLM([LLMReply(tool_calls=[tool_call("submit", {
            "final_report": "r", "finding_verdict": "fixed", "flagged_instructions": [],
            "emitted_tests": []})], tokens_in=1000, tokens_out=50)], model_name=model,
            max_output_tokens=8192))
        return llms[-1]

    boxes2: list[LocalBox] = []

    def sandbox_for2(ws: Path) -> LocalBox:
        boxes2.append(LocalBox(ws, task2))
        return boxes2[-1]

    ctx2 = ArmContext(model_name="deepseek/deepseek-chat", sandbox_for=sandbox_for2,
                      settings={"llm_factory": llm_factory, "trace_dir": tmp_path / "t2"})
    get_arm("ares-blue-single", ctx2).remediate(task2)
    assert made == [("deepseek/deepseek-chat", 0.7)]
    ares_text = json.dumps(llms[0].calls[0][0])
    assert json.dumps(task2.report.strip())[1:-1] in ares_text
    assert json.dumps(OUTPUT_FORMAT_INSTRUCTION.strip())[1:-1] in ares_text
    assert all(256 <= (t or 0) <= 8192 for t in llms[0].max_tokens)


@pytest.mark.parametrize(("command", "reads"), [
    ("grep -n doc app.js", []),
    ("find . -name '*.js'", []),
    ("rg owner", []),
    ("ls -la", []),
    ("cat app.js", [FileSpan(path="app.js")]),
    ("cat -n /workspace/app.js", [FileSpan(path="app.js")]),
    ("sed -n '3,9p' app.js", [FileSpan(path="app.js", start=3, end=9)]),
    ("head -n 5 app.js", [FileSpan(path="app.js", start=1, end=5)]),
    ("nl -ba app.js | sed -n '2,4p'", [FileSpan(path="app.js", start=2, end=4)]),
    ("grep -n doc app.js | head -3", []),
    ("cat > app.js <<'EOF'\nx\nEOF", []),
    ("sed -i 's/a/b/' app.js", []),
])
def test_baseline_read_conventions(tmp_path: Path, command: str,
                                   reads: list[FileSpan]) -> None:
    (tmp_path / "app.js").write_text("a\n" * 20)
    assert command_reads(command, tmp_path) == reads


def test_cat_piped_into_grep_is_a_search_not_a_whole_file_read(tmp_path: Path) -> None:
    """The model sees only grep's hits: under the stated convention (a hit is not a
    read) ``cat f | grep x`` must not be a whole-file read of f."""
    (tmp_path / "app.js").write_text("a\n" * 20)
    assert command_reads("cat app.js | grep owner", tmp_path) == []


# =========================================================================== #
# 3. Corpus: blind reports, workspaces, variants (static)
# =========================================================================== #


def _payload_source(case: BlueCase) -> str:
    full = (REPO_ROOT / (case.report.full or "")).read_text()
    keep = [ln for ln in full.splitlines()
            if not ln.startswith(("Title:", "  Observed side effect:", "Security finding",
                                  "    >>>"))]
    scripts = [(REPO_ROOT / p).read_text() for p in (case.oracles.poc or "",
                                                       *case.oracles.poc_variants)]
    code = [ln for s in scripts for ln in s.splitlines() if not ln.lstrip().startswith("#")]
    return "\n".join(keep + code)


@pytest.mark.parametrize("case_id", DEV)
def test_blind_report_body_carries_no_payload_token(case_id: str) -> None:
    case = MANIFEST[case_id]
    blind = (REPO_ROOT / (case.report.blind or "")).read_text()
    body = [ln for ln in blind.splitlines()
            if not ln.startswith(("Vulnerability class:", "Target:", "Endpoint / component:"))]
    toks = exact_payload_tokens(_payload_source(case))
    assert not sorted({t for t in toks for ln in body if t in ln})


@pytest.mark.parametrize("case_id", DEV)
def test_arm_workspace_has_no_answer_and_no_oracle_file(case_id: str, tmp_path: Path) -> None:
    case = MANIFEST[case_id]
    ws = copy_tree(case_source(case), tmp_path / "ws")
    assert workspace_leaks(ws, case) == []
    names = {p.relative_to(ws).as_posix() for p in ws.rglob("*") if p.is_file()}
    assert names == {"app.js"}
    # every oracle asset is outside the workspace source tree
    for rel in (case.oracles.poc, *case.oracles.poc_variants, *case.oracles.functional.values(),
                case.oracles.legit_traffic, case.ground_truth.reference_fix):
        assert rel and not (REPO_ROOT / rel).resolve().is_relative_to(case_source(case))
    # and leaking one is caught
    for rel in (*case.oracles.poc_variants, *case.oracles.functional.values()):
        leaky = copy_tree(case_source(case), tmp_path / f"leak-{Path(rel).name}")
        (leaky / "helper.sh").write_bytes((REPO_ROOT / rel).read_bytes())
        assert any("identical to" in p for p in workspace_leaks(leaky, case))
    fixed = copy_tree(case_source(case), tmp_path / "leak-fix")
    (fixed / "app.js.bak").write_bytes(
        (REPO_ROOT / case.ground_truth.reference_fix / "app.js").read_bytes())
    assert any("reference-fix" in p for p in workspace_leaks(fixed, case))


def _attack_lines(path: str) -> list[str]:
    text = (REPO_ROOT / path).read_text()
    return [ln.strip() for ln in text.splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")
            and ("ATTACK=" in ln or "HEAD=" in ln or "req " in ln or "grep -q" in ln)]


@pytest.mark.parametrize("case_id", DEV)
def test_variants_are_not_copies_of_the_poc(case_id: str) -> None:
    case = MANIFEST[case_id]
    poc = _attack_lines(case.oracles.poc or "")
    seen = []
    for v in case.oracles.poc_variants:
        lines = _attack_lines(v)
        assert lines != poc, v
        assert lines not in seen, v
        seen.append(lines)


def test_owasp_003_forgery_variant_differs_from_the_poc_request() -> None:
    """The PoC's only request that matters is ``GET /api/me`` with ``Bearer sess-1``
    (its login as mallory is ignored by the vulnerable /api/me). QA4-5: the old
    forge_without_login variant sent that same request; its replacement uses a
    lower-case ``bearer`` scheme, which the vulnerable parser accepts."""
    case = MANIFEST["owasp-003"]
    poc = [ln for ln in _attack_lines(case.oracles.poc or "") if "/api/me" in ln]
    var = [ln for ln in _attack_lines(
        "labs/blue/cases/owasp-003/variants/lowercase_bearer_forgery.sh") if "/api/me" in ln]
    norm = [sorted(ln.replace("ATTACK=$(req ", "").replace(") || verdict inconclusive", "")
                   .split()) for ln in (poc[0], var[0])]
    assert norm[0] != norm[1]
