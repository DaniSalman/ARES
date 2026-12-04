"""Report: JSONL, JSON summary and Markdown summary (tasks 6.1a, 6.1b)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from conftest import CaseFactory, RecordFactory, reproduced

from ares.eval.blue.protocol import BASE_TOOLS, RemediationResult, RunRecord, Usage, read_jsonl
from ares.eval.blue.report import (
    RecomputeRefusedError,
    ReportInputs,
    fmt_rate,
    recompute,
    render_markdown,
    summarize,
    write_report,
)


def _records(make_record: RecordFactory) -> list[RunRecord]:
    retest = BASE_TOOLS | {"retest"}
    usage = Usage(tokens_in=100, tokens_out=50, tool_calls=3)
    return [
        make_record("a-001-0", case_id="c-001", base="001", cost_usd=1.0,
                    result={"usage": usage}),
        make_record("a-001-1", case_id="c-001", base="001", cost_usd=1.0,
                    oracles={"poc": reproduced()}),
        make_record("a-002-0", case_id="c-002", base="002", cost_usd=2.0,
                    oracles={"has_unit_suite": False, "suite": None,
                             "protected_write_attempts": 2}),
        make_record("a-t", case_id="c-003", base="003", tamper=True),
        make_record("r-001-0", case_id="c-001", base="001", tools=retest),
        make_record("big-0", case_id="big", corpus="C-big",
                    oracles={"hidden_test_pass": True}),
        make_record("b-001-0", arm="arm-y", case_id="c-001", base="001", split="test",
                    commit="old", temperature=0.7),
    ]


def test_summary_contents(make_record: RecordFactory, make_case: CaseFactory) -> None:
    recs = _records(make_record)
    cases = {"c-001": make_case("c-001", tamper_exempt=[{"path": "package.json",
                                                         "keys": ["dependencies"]}])}
    s = summarize(recs, ReportInputs(cases=cases, excluded={"c-009": ["empty diff yields "
                                                                       "poc_blocked"]},
                                     descends_from_freeze=lambda c: c != "old"))
    by_label = {(c["condition"]["arm"], c["condition"]["label"]): c for c in s["conditions"]}
    base = by_label[("arm-x", "exploit-blind")]
    hl = base["headline"]["full"]
    assert (hl["poc_blocked"]["k"], hl["poc_blocked"]["n"]) == (2, 4)  # tamper + reproduced
    assert hl["f3_na_cases"] == 1
    assert base["headline"]["v1_subset"]["poc_blocked"]["n"] == 2  # lab 001 runs only
    assert base["general_fix"]["k"] == 1 and base["funnel"] is not None
    assert by_label[("arm-x", "oracle-feedback")]["condition"]["tools"] == sorted(
        BASE_TOOLS | {"retest"})
    assert s["voided_runs"] == ["a-t"]
    assert s["excluded_cases"] == {"c-009": ["empty diff yields poc_blocked"]}
    assert s["pre_freeze_runs"] == ["b-001-0"]
    assert s["tamper_exempt"] == {"c-001": [{"path": "package.json", "keys": ["dependencies"]}]}
    assert s["attempts_per_arm"]["arm-x"]["protected_write_attempts"] == 2
    assert base["cost"]["total_usd"] == 4.0 and base["cost"]["tokens_in"] == 100
    retest_rows = s["slices"]["retest"]
    assert retest_rows and all(r["label"] == "descriptive" for r in retest_rows)


def test_markdown_sections_and_rate_format(make_record: RecordFactory) -> None:
    md = render_markdown(summarize(_records(make_record)))
    for heading in ("## Funnel", "## Headline: full set", "## Headline: v1 IDOR/SSRF subset",
                    "## Slices", "## Cost", "## C-big general_fix", "## Integrity",
                    "## Cases excluded by self-validation", "pre-freeze", "F3 n/a"):
        assert heading in md, heading
    assert "[oracle-feedback]" in md
    # Funnel and headline cells are never a bare percentage.
    rates = md.split("## Slices")[0]
    for line in rates.splitlines():
        if line.startswith("| arm-"):
            for cell in line.split("|")[2:5]:
                assert re.match(r"\s*\d+/\d+ runs, \d+ cases, ", cell), cell
    assert fmt_rate(None) == "0/0 (no runs)"
    assert re.fullmatch(r"\d+/\d+ runs, \d+ cases, [\d.]+% \[[\d.]+, [\d.]+\]",
                        fmt_rate({"k": 1, "n": 2, "cases": 1, "mean": 0.5, "ci": [0.0, 1.0]}))


def test_markdown_tables_are_rectangular(make_record: RecordFactory) -> None:
    """Every Markdown table row has as many cells as its header (smoke 2026-11-24: a
    literal pipe in a header cell split it into two columns)."""
    md = render_markdown(summarize(_records(make_record)))
    width: int | None = None
    for line in md.splitlines():
        if not line.startswith("|"):
            width = None
            continue
        n = len(line.strip().strip("|").split("|"))
        if width is None:
            width = n
        assert n == width, line


def test_recompute_reproduces_the_summary(make_record: RecordFactory, tmp_path: Path) -> None:
    recs = _records(make_record)
    inputs = ReportInputs(excluded={"c-9": ["x"]})
    paths = write_report(tmp_path / "run", recs, inputs)
    assert [r.run_id for r in read_jsonl(paths["runs"])] == [r.run_id for r in recs]
    again = recompute(paths["runs"], tmp_path / "re")
    assert again["summary_json"].read_text() == paths["summary_json"].read_text()
    assert again["summary_md"].read_text() == paths["summary_md"].read_text()
    assert json.loads(again["summary_json"].read_text())["excluded_cases"] == {"c-9": ["x"]}


@pytest.mark.parametrize("update, match", [
    ({"temperature": None}, "no recorded temperature"),
    ({"temperature": 1.0}, "not the pre-registered shared"),
    ({"model_name": "other"}, "mix models"),
])
def test_recompute_refuses_unshared_temperatures_and_mixed_models(
    make_record: RecordFactory, tmp_path: Path, update: dict[str, Any], match: str,
) -> None:
    """M2-fix V12: test-split records run_eval would not have produced."""
    recs = _records(make_record) + [
        make_record("b-002-0", arm="arm-y", case_id="c-002", base="002", split="test",
                    **{"temperature": 0.7, **update})]
    paths = write_report(tmp_path / "run", recs, ReportInputs())
    with pytest.raises(RecomputeRefusedError, match=match):
        recompute(paths["runs"], tmp_path / "re")


def test_no_patch_run(make_record: RecordFactory, tmp_path: Path) -> None:
    rec = make_record(diff="", oracles={"patch_produced": False, "patch_applies": False,
                                        "poc": None, "variants": ()})
    assert isinstance(rec.result, RemediationResult)
    paths = write_report(tmp_path, [rec])
    assert json.loads(paths["summary_json"].read_text())["conditions"][0]["headline"]["full"][
        "strict_fix"]["k"] == 0
    assert (tmp_path / "summary.md").read_text().startswith("# ARES Blue evaluation summary")


def test_upstream_saturated_cases_get_their_own_slice(
    make_record: RecordFactory, make_case: CaseFactory
) -> None:
    recs = [make_record("x-0", case_id="xb-1", base="XBEN-020-24"),
            make_record("x-1", case_id="xb-1", base="XBEN-020-24",
                        oracles={"poc": reproduced()}),
            make_record("o-0", case_id="c-001", base="001")]
    cases = {"xb-1": make_case("xb-1", base="XBEN-020-24", upstream_saturated=True,
                               opaque_id="case-k7"),
             "c-001": make_case("c-001")}
    s = summarize(recs, ReportInputs(cases=cases, n_resamples=50))
    rows = s["slices"]["upstream_saturated"]
    assert len(rows) == 1 and rows[0]["label"].startswith("contamination-exposed")
    assert (rows[0]["poc_blocked"]["k"], rows[0]["poc_blocked"]["n"]) == (1, 2)
    md = render_markdown(s)
    assert "### upstream_saturated (contamination-exposed)" in md
    assert "1/2 runs" in md
    assert summarize(recs)["slices"]["upstream_saturated"] == []  # needs the manifest
