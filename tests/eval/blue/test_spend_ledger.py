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
    from ares.eval.blue.cases import REPO_ROOT

    assert _spend_ledger(None) == REPO_ROOT / "eval-out" / "spend.jsonl"
    monkeypatch.setenv("ARES_SPEND_LEDGER", str(tmp_path / "g.jsonl"))
    assert _spend_ledger(None) == (tmp_path / "g.jsonl").resolve()
    assert _spend_ledger(str(tmp_path / "f.jsonl")) == (tmp_path / "f.jsonl").resolve()
    args = build_parser().parse_args(["eval", "blue", "--split", "dev",
                                      "--spend-ledger", "x.jsonl"])
    assert args.spend_ledger == "x.jsonl"
