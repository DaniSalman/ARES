"""Confirmatory analysis: H1, H2a, H2b with Holm over 3 (pre-registration, task 6.3b)."""

from __future__ import annotations

import pytest
from conftest import RecordFactory, blocked, reproduced

from ares.eval.blue.confirmatory import (
    ConfirmatoryRefusedError,
    confirmatory_analysis,
    confirmatory_summary,
)
from ares.eval.blue.protocol import BASE_TOOLS, RunRecord
from ares.eval.blue.report import ReportInputs, render_markdown, summarize

CASES = [f"t{i}" for i in range(8)]


def after_tag(commit: str) -> bool:
    return commit != "old"


def _runs(make_record: RecordFactory, **common: object) -> list[RunRecord]:
    recs: list[RunRecord] = []
    for c in CASES:
        for rep in range(3):
            kw = {"case_id": c, "split": "test", "commit": "new", "repetition": rep,
                  "temperature": 0.7, **common}
            recs += [
                make_record(f"champ-{c}-{rep}", arm="ares-blue", **kw),
                make_record(f"base-{c}-{rep}", arm="baseline-harness",
                            oracles={"poc": reproduced()}, **kw),
                make_record(f"s-blind-{c}-{rep}", arm="ares-blue-single",
                            oracles={"poc": reproduced()}, **kw),
                make_record(f"s-full-{c}-{rep}", arm="ares-blue-single", exposure="full",
                            oracles={"poc": blocked(), "variants": (reproduced("v1"),)}, **kw),
            ]
    return recs


def test_all_three_supported(make_record: RecordFactory) -> None:
    res = {h.id: h for h in confirmatory_analysis(_runs(make_record), after_tag)}
    assert set(res) == {"H1", "H2a", "H2b"}
    h1, h2a, h2b = res["H1"], res["H2a"], res["H2b"]
    assert h1.n_pairs == 8 and h1.delta == pytest.approx(1.0)
    assert h2a.delta == pytest.approx(1.0)
    # H2b: the variants hold on blind runs and reproduce on full runs.
    assert h2b.metric == "reattack_hold" and h2b.delta == pytest.approx(-1.0)
    assert h1.p_value == pytest.approx(2 / 256)
    assert h1.p_holm == pytest.approx(3 * 2 / 256)
    assert h1.supported and h2a.supported and h2b.supported
    assert all(h.label == "confirmatory" for h in res.values())


def test_direction_matters(make_record: RecordFactory) -> None:
    # Swap the arms' outcomes: baseline wins, so H1 is not supported despite a small p.
    recs = [
        r.model_copy(update={"arm": {"ares-blue": "baseline-harness",
                                     "baseline-harness": "ares-blue"}.get(r.arm, r.arm)})
        for r in _runs(make_record)
    ]
    h1 = next(h for h in confirmatory_analysis(recs, after_tag) if h.id == "H1")
    assert h1.delta == pytest.approx(-1.0) and not h1.supported


def test_only_post_freeze_test_reference_runs_count(make_record: RecordFactory) -> None:
    recs = _runs(make_record)
    extra = [
        make_record("dev-1", arm="ares-blue", case_id="d1", split="dev",
                    oracles={"poc": reproduced()}),
        make_record("retest-1", arm="ares-blue", case_id="t0", split="test", commit="new",
                    tools=BASE_TOOLS | {"retest"}, oracles={"poc": reproduced()}),
        make_record("b-1", arm="ares-blue", case_id="t1", split="test", commit="new",
                    comments="B", oracles={"poc": reproduced()}),
    ]
    a = confirmatory_analysis(recs, after_tag)
    b = confirmatory_analysis(recs + extra, after_tag)
    assert [(h.n_pairs, h.delta) for h in a] == [(h.n_pairs, h.delta) for h in b]


def test_refuses_without_tag_or_with_pre_freeze_runs(make_record: RecordFactory) -> None:
    recs = _runs(make_record)
    with pytest.raises(ConfirmatoryRefusedError, match="no freeze tag"):
        confirmatory_analysis(recs, None)
    stale = recs + [make_record("stale", arm="ares-blue", case_id="t0", split="test",
                                commit="old")]
    with pytest.raises(ConfirmatoryRefusedError, match="predate the freeze tag.*stale"):
        confirmatory_analysis(stale, after_tag)
    assert confirmatory_summary(stale, after_tag)["status"] == "refused"


def test_missing_arm_is_not_supported(make_record: RecordFactory) -> None:
    recs = [r for r in _runs(make_record) if r.arm != "baseline-harness"]
    h1 = next(h for h in confirmatory_analysis(recs, after_tag) if h.id == "H1")
    assert h1.n_pairs == 0 and h1.p_value == 1.0 and not h1.supported


def test_report_block(make_record: RecordFactory) -> None:
    recs = _runs(make_record)
    ok = summarize(recs, ReportInputs(descends_from_freeze=after_tag, n_resamples=50))
    assert ok["confirmatory"]["status"] == "ok"
    md = render_markdown(ok)
    assert "## Confirmatory analysis" in md and "| H1 |" in md and "descriptive" in md
    refused = summarize(recs, ReportInputs(n_resamples=50))
    assert refused["confirmatory"]["status"] == "refused"
    assert "Refused: no freeze tag" in render_markdown(refused)


@pytest.mark.parametrize("update, match", [
    ({"temperature": None}, "no recorded temperature"),
    ({"temperature": 0.2}, "not the pre-registered shared 0.7"),
    ({"model_name": "other-model"}, "mix models"),
])
def test_refuses_unshared_temperature_or_mixed_models(
    make_record: RecordFactory, update: dict[str, object], match: str,
) -> None:
    """M2-fix V12: one run at another temperature, unrecorded, or another model."""
    recs = _runs(make_record)
    recs[0] = recs[0].model_copy(update=update)
    with pytest.raises(ConfirmatoryRefusedError, match=match):
        confirmatory_analysis(recs, after_tag)
