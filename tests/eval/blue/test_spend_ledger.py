"""N2: one global spend ledger; the cap applies to its total across --out directories."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from ares.eval.blue import run as run_mod
from ares.eval.blue.cases import BlueCase
from ares.eval.blue.oracles import Execution
from ares.eval.blue.protocol import (
    Budget,
    OracleOutcomes,
    RemediationResult,
    RemediationTask,
    Usage,
)
from ares.eval.blue.run import RunConfig, global_spend, run_eval
from ares.eval.blue.sandbox import EgressSelfTest


@dataclass
class _Cfg:
    work_root: Path
    repo_root: Path


class FakeExecutor:
    def __init__(self, root: Path) -> None:
        self.cfg = _Cfg(root, root)

    def prepare(self, case: Any) -> None:
        pass

    def workspace(self, case: Any, dest: Path) -> Path:
        dest.mkdir(parents=True)
        (dest / "app.py").write_text("x\n")
        return dest

    def execute(self, case: Any, result: RemediationResult, *, provenance: str) -> Execution:
        return Execution(case_id=case.id, status="scored",
                         outcomes=OracleOutcomes(patch_produced=False, patch_applies=False))


class Spender:
    name = "ares-blue-stub"

    def __init__(self) -> None:
        self.n = 0

    def remediate(self, task: RemediationTask) -> RemediationResult:
        self.n += 1  # 50k output tokens at $4/M = $0.20
        return RemediationResult(diff="", usage=Usage(tokens_out=50_000), stopped_by="submit")




@pytest.fixture
def prices(tmp_path: Path) -> Path:
    p = tmp_path / "prices.yaml"
    p.write_text("models:\n  fake/priced:\n    input_per_mtok: 1.0\n"
                 "    cached_per_mtok: 0.1\n    output_per_mtok: 4.0\n"
                 "    retrieved: '2026-11-24'\n")
    return p


def _run(tmp: Path, out: str, ledger: Path, prices: Path, cases: Sequence[BlueCase],
         monkeypatch: pytest.MonkeyPatch, cap: float = 0.85) -> Spender:
    arm = Spender()
    monkeypatch.setattr(run_mod, "get_arm", lambda _n, _c: arm)
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cs: (list(cs), {}))
    cfg = RunConfig(arms=("ares-blue-stub",), budget=Budget(
        max_tokens=100_000, max_tool_calls=10, max_wall_s=60), commit="c", repetitions=1,
        model_name="fake/priced", max_spend_usd=cap, prices_file=prices, spend_ledger=ledger)
    run_eval(cases, cfg, executor=FakeExecutor(tmp),  # type: ignore[arg-type]
             egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp / out)
    return arm


def test_the_cap_applies_across_out_directories(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = tmp_path / "eval-out" / "spend.jsonl"
    cases = [make_case(f"c{i}") for i in range(4)]
    # worst = $0.40 per attempt; real = $0.20. 0 + 0.4, 0.2 + 0.4 <= 0.85: two runs.
    first = _run(tmp_path, "screen-a", ledger, prices, cases[:2], monkeypatch)
    assert first.n == 2
    # A NEW --out directory may not reset the cap: 0.40 + 0.40 <= 0.85 -> one more,
    # then 0.60 + 0.40 > 0.85.
    second = _run(tmp_path, "screen-b", ledger, prices, cases, monkeypatch)
    assert second.n == 1
    entries = [json.loads(ln) for ln in ledger.read_text().splitlines()]
    assert len(entries) == 3 and {Path(e["out"]).name for e in entries} == {"screen-a",
                                                                           "screen-b"}
    summary = json.loads((tmp_path / "screen-b" / "summary.json").read_text())
    assert summary["spend"]["spent_usd"] == pytest.approx(0.60)
    assert summary["spend"]["ledger"] == str(ledger)
    assert "spend cap" in summary["stopped"]


def test_a_legacy_out_ledger_counts_once(tmp_path: Path) -> None:
    """An --out directory written before the global ledger (the smoke run) counts, and
    entries already in the global ledger are not counted twice."""
    out = tmp_path / "smoke"
    out.mkdir()
    (out / "spend.jsonl").write_text(
        json.dumps({"run_id": "r1", "attempt": 1, "cost_usd": 0.0024}) + "\n"
        + json.dumps({"run_id": "r2", "attempt": 1, "cost_usd": 0.01}) + "\n")
    ledger = tmp_path / "spend.jsonl"
    ledger.write_text(json.dumps({"run_id": "r2", "attempt": 1, "cost_usd": 0.01,
                                  "out": str(out.resolve())}) + "\n"
                      + json.dumps({"run_id": "x", "attempt": 1, "cost_usd": 0.5,
                                    "out": "/elsewhere"}) + "\n")
    assert global_spend(ledger, out) == pytest.approx(0.5 + 0.01 + 0.0024)
    assert global_spend(tmp_path / "absent.jsonl", out) == pytest.approx(0.0124)


def test_cli_ledger_default_and_overrides(monkeypatch: pytest.MonkeyPatch,
                                          tmp_path: Path) -> None:
    from ares.cli import _spend_ledger, build_parser

    # QA5-5: user-level, shared by every clone and worktree (HOME is a tmp dir in tests)
    assert _spend_ledger(None) == Path.home() / ".ares" / "spend.jsonl"
    assert str(Path.home()).startswith(str(tmp_path))
    monkeypatch.setenv("ARES_SPEND_LEDGER", str(tmp_path / "g.jsonl"))
    assert _spend_ledger(None) == (tmp_path / "g.jsonl").resolve()
    assert _spend_ledger(str(tmp_path / "f.jsonl")) == (tmp_path / "f.jsonl").resolve()
    args = build_parser().parse_args(["eval", "blue", "--split", "dev",
                                      "--spend-ledger", "x.jsonl"])
    assert args.spend_ledger == "x.jsonl"


# --------------------------------------------------------------------------- #
# N10 / N11: scored runs are never lost
# --------------------------------------------------------------------------- #


class Crasher(Spender):
    def __init__(self, exc: BaseException, on: int) -> None:
        super().__init__()
        self.exc, self.on = exc, on

    def remediate(self, task: RemediationTask) -> RemediationResult:
        if self.n + 1 == self.on:
            self.n += 1
            raise self.exc
        return super().remediate(task)


def _cfg(prices: Path, ledger: Path, arms: tuple[str, ...] = ("ares-blue-stub",),
         cap: float | None = None) -> RunConfig:
    return RunConfig(arms=arms, budget=Budget(max_tokens=100_000, max_tool_calls=10,
                                              max_wall_s=60),
                     commit="c", repetitions=1, model_name="fake/priced", max_spend_usd=cap,
                     prices_file=prices, spend_ledger=ledger)


def _go(tmp: Path, cfg: RunConfig, cases: Sequence[BlueCase]) -> None:
    run_eval(cases, cfg, executor=FakeExecutor(tmp),  # type: ignore[arg-type]
             egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp / "out")


def test_a_hard_crash_still_leaves_the_scored_runs_on_disk(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """N10: a BaseException that skips every handler (SystemExit here, a SIGKILL in
    life) cannot lose run 1: its record was appended the moment it was scored."""
    arm = Crasher(SystemExit(9), on=2)
    monkeypatch.setattr(run_mod, "get_arm", lambda _n, _c: arm)
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cs: (list(cs), {}))
    with pytest.raises(SystemExit):
        _go(tmp_path, _cfg(prices, tmp_path / "g.jsonl"), [make_case("c1"), make_case("c2")])
    lines = (tmp_path / "out" / "runs.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["case_id"] == "c1"


def test_an_unexpected_error_writes_the_report_then_re_raises(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    arm = Crasher(KeyError("bug"), on=2)
    monkeypatch.setattr(run_mod, "get_arm", lambda _n, _c: arm)
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cs: (list(cs), {}))
    with pytest.raises(KeyError):
        _go(tmp_path, _cfg(prices, tmp_path / "g.jsonl"), [make_case("c1"), make_case("c2")])
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert summary["n_runs"] == 1 and "unexpected KeyError" in summary["stopped"]


def test_a_stop_never_deletes_a_prior_paid_run(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """N11: invocation 1 runs arm-a; invocation 2 adds arm-b and stops at the cap
    before b runs. a's run (paid, prior) stays although its cell is incomplete."""
    made: dict[str, Spender] = {}

    def get(name: str, _ctx: Any) -> Spender:
        made[name] = Spender()
        made[name].name = name
        return made[name]

    monkeypatch.setattr(run_mod, "get_arm", get)
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cs: (list(cs), {}))
    ledger = tmp_path / "g.jsonl"
    _go(tmp_path, _cfg(prices, ledger, ("arm-a",), cap=0.55), [make_case("c1")])
    assert made["arm-a"].n == 1
    _go(tmp_path, _cfg(prices, ledger, ("arm-a", "arm-b"), cap=0.55), [make_case("c1")])
    assert made["arm-a"].n == 0 and made["arm-b"].n == 0  # 0.20 + 0.40 > 0.55
    lines = (tmp_path / "out" / "runs.jsonl").read_text().splitlines()
    assert [json.loads(ln)["arm"] for ln in lines] == ["arm-a"]


# --------------------------------------------------------------------------- #
# Validator M4-LOW: --recompute reports the global ledger; dirty tree; atomic rewrite
# --------------------------------------------------------------------------- #


def test_recompute_reports_the_global_ledger(tmp_path: Path, make_record: Any) -> None:
    from ares.eval.blue.protocol import write_jsonl
    from ares.eval.blue.report import recompute

    out = tmp_path / "screen"
    out.mkdir()
    write_jsonl([make_record("r0")], out / "runs.jsonl")
    (out / "spend.jsonl").write_text(json.dumps({"run_id": "r0", "attempt": 1,
                                                 "cost_usd": 0.01}) + "\n")
    ledger = tmp_path / "g.jsonl"
    ledger.write_text(json.dumps({"run_id": "r0", "attempt": 1, "cost_usd": 0.01,
                                  "out": str(out.resolve())}) + "\n"
                      + json.dumps({"run_id": "x", "attempt": 1, "cost_usd": 0.5,
                                    "out": "/other"}) + "\n")
    s = json.loads(recompute(out / "runs.jsonl", tmp_path / "re", spend_cap_usd=1.9,
                             spend_ledger=ledger)["summary_json"].read_text())
    assert s["spend"]["spent_usd"] == pytest.approx(0.51)
    assert s["spend"]["ledger"] == str(ledger)
    local = json.loads(recompute(out / "runs.jsonl", tmp_path / "re2")["summary_json"]
                       .read_text())
    assert local["spend"]["spent_usd"] == pytest.approx(0.01)


def test_head_commit_flags_a_dirty_tree() -> None:
    from ares.cli import _head_commit
    from ares.tooling.runner import ToolResult

    class Git:
        def __init__(self, status: str) -> None:
            self.status = status

        def run(self, argv: list[str], **_k: Any) -> ToolResult:
            if "rev-parse" in argv:
                return ToolResult(argv, 0, "abc123\n", "")
            return ToolResult(argv, 0, self.status, "")

    assert _head_commit(Git("")) == "abc123"  # type: ignore[arg-type]
    assert _head_commit(Git(" M src/x.py\n")) == "abc123+dirty"  # type: ignore[arg-type]


def test_write_jsonl_is_atomic(tmp_path: Path, make_record: Any,
                               monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.eval.blue import protocol

    path = tmp_path / "runs.jsonl"
    protocol.write_jsonl([make_record("r0"), make_record("r1")], path)
    before = path.read_text()

    def boom(*_a: Any, **_k: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("os.replace", boom)
    with pytest.raises(OSError):
        protocol.write_jsonl([make_record("r9")], path)
    assert path.read_text() == before  # the old file is intact
    assert sorted(p.name for p in tmp_path.iterdir()) == ["runs.jsonl"]  # no temp left
