"""Every committed experiment must match its expected result. Needs Node 22+."""

from __future__ import annotations

import pytest

from ares.game_v0 import experiments, labs_demo

needs_node = pytest.mark.skipif(
    (labs_demo.node_major() or 0) < labs_demo.MIN_NODE, reason="needs Node 22+"
)


@needs_node
def test_all_experiments_match_their_expected_result(tmp_path):
    exps = experiments.load(labs_demo.DEMO_DIR, ["all"])
    assert len(exps) >= 10
    results = [experiments.run_one(e, labs_demo.DEMO_DIR, tmp_path, "t") for e in exps]
    failed = [(r["id"], r["expected"], r["observed"]) for r in results if not r["passed"]]
    assert not failed


def test_a_mismatch_is_reported_as_a_failure_and_recorded_as_one(tmp_path):
    result = {"id": "E99", "title": "t", "lab": "001", "passed": False,
              "expected": {"outcome": "hardened"}, "observed": {"outcome": "incomplete"}}
    assert "FAIL  E99" in experiments.report([result])
    ledger = tmp_path / "ledger.md"
    ledger.write_text("")
    experiments.record([result], "run-x", ledger)
    row = ledger.read_text()
    assert "**FAIL**" in row and "outcome: incomplete" in row and "run-x" in row


def test_unknown_experiment_is_an_error():
    with pytest.raises(SystemExit):
        experiments.load(labs_demo.DEMO_DIR, ["E404"])
