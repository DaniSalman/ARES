"""The ground-truth demo on real OWASP lab code. Needs Node 22+ (skipped otherwise)."""

from __future__ import annotations

import json

import pytest

from ares.game_v0 import labs_demo


@pytest.mark.skipif((labs_demo.node_major() or 0) < labs_demo.MIN_NODE, reason="needs Node 22+")
def test_every_lab_game_hardens_with_zero_false_fixed(tmp_path, capsys):
    assert labs_demo.main(["--runs", str(tmp_path), "--run-id", "t"]) == 0
    results = json.loads((tmp_path / "t" / "summary.json").read_text())
    assert [r["outcome"] for r in results] == ["hardened"] * len(results)
    assert all(r["invented_finding"] == "rejected" for r in results)
    validation = [row for r in results for row in r["validation"]]
    assert all(row["ok"] for row in validation)
    assert not [row for row in validation if row["got"] == "fixed" and row["expected"] != "fixed"]
