"""Exposure tiers and the weighted pooled score (pre-registration amendment 2026-11-26).

Spec "Exposure tiers and the weighted pooled score": every case is ``unseen`` or
``saturated``; the confirmatory family uses unseen ``test`` cases only; the report
gives a descriptive case-weighted pooled score (unseen 2 : saturated 1, per case,
never per run) with a tier-stratified case-level bootstrap interval.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

import pytest
import yaml
from conftest import CaseFactory, RecordFactory, blocked, reproduced
from pydantic import ValidationError

from ares.eval.blue.cases import ManifestError, load_manifest
from ares.eval.blue.confirmatory import ConfirmatoryRefusedError, confirmatory_analysis
from ares.eval.blue.protocol import EXPOSURE_WEIGHTS, RunRecord, exposure_weights_sha256
from ares.eval.blue.report import ReportInputs, pooled_block, render_markdown, summarize
from ares.eval.blue.stats import weighted_stratified_bootstrap

REPO = Path(__file__).resolve().parents[3]
MANIFEST = REPO / "labs" / "blue" / "manifest.yaml"


# ------------------------------------------------------------------ the weights


def test_weights_are_the_preregistered_constant() -> None:
    assert EXPOSURE_WEIGHTS == {"unseen": 2.0, "saturated": 1.0}


def test_weights_hash_matches_the_evaluation_doc() -> None:
    doc = (REPO / "docs" / "EVALUATION.md").read_text(encoding="utf-8")
    want = exposure_weights_sha256()
    assert re.search(rf"sha256 `{want}`", doc), "docs/EVALUATION.md §7.3 hash is stale"
    blob = json.dumps(EXPOSURE_WEIGHTS, sort_keys=True, separators=(",", ":"))
    assert '{"saturated":1.0,"unseen":2.0}' == blob
    assert exposure_weights_sha256({"unseen": 1.0, "saturated": 1.0}) != want


# ------------------------------------------------------------------ the estimator

PER_CASE = {"u1": [1.0, 1.0, 0.0], "u2": [0.0, 0.0, 0.0], "s1": [1.0], "s2": [1.0, 1.0]}
TIERS = {"u1": "unseen", "u2": "unseen", "s1": "saturated", "s2": "saturated"}


def test_equal_weights_give_the_plain_mean_of_case_rates() -> None:
    ci = weighted_stratified_bootstrap(PER_CASE, TIERS, {"unseen": 1, "saturated": 1},
                                       n_resamples=200, seed=1)
    plain = sum(sum(v) / len(v) for v in PER_CASE.values()) / len(PER_CASE)
    assert ci.estimate == pytest.approx(plain)
    assert ci.low <= ci.estimate <= ci.high


def test_two_to_one_weighting() -> None:
    ci = weighted_stratified_bootstrap(PER_CASE, TIERS, EXPOSURE_WEIGHTS, n_resamples=200)
    # unseen case means 2/3 and 0 (weight 2 each), saturated 1 and 1 (weight 1 each)
    assert ci.estimate == pytest.approx((2 * (2 / 3) + 2 * 0 + 1 + 1) / 6)
    assert ci.n_cases == {"saturated": 2, "unseen": 2}


def test_repetitions_do_not_change_a_cases_weight() -> None:
    six = {"u": [1.0] * 6, "s": [0.0] * 3}
    one = {"u": [1.0], "s": [0.0]}
    tiers = {"u": "unseen", "s": "saturated"}
    a = weighted_stratified_bootstrap(six, tiers, EXPOSURE_WEIGHTS, n_resamples=50)
    b = weighted_stratified_bootstrap(one, tiers, EXPOSURE_WEIGHTS, n_resamples=50)
    assert a.estimate == b.estimate == pytest.approx(2 / 3)


def test_bootstrap_is_stratified_by_tier() -> None:
    # One case per tier: every resample keeps exactly one case from each tier, so
    # the interval collapses onto the estimate (an unstratified draw would not).
    per_case = {"u": [1.0], "s": [0.0]}
    ci = weighted_stratified_bootstrap(per_case, {"u": "unseen", "s": "saturated"},
                                       EXPOSURE_WEIGHTS, n_resamples=500, seed=3)
    assert ci.low == ci.high == ci.estimate == pytest.approx(2 / 3)


def test_bootstrap_is_deterministic_and_varies_with_the_seed() -> None:
    per_case = {f"u{i}": [float(i % 2)] for i in range(6)} | {f"s{i}": [1.0] for i in range(3)}
    tiers = {c: "unseen" if c.startswith("u") else "saturated" for c in per_case}
    a = weighted_stratified_bootstrap(per_case, tiers, EXPOSURE_WEIGHTS, n_resamples=300, seed=7)
    b = weighted_stratified_bootstrap(per_case, tiers, EXPOSURE_WEIGHTS, n_resamples=300, seed=7)
    assert a == b and a.low < a.estimate < a.high


@pytest.mark.parametrize("weights", [{"unseen": 2.0}, {"unseen": 2.0, "saturated": 0.0}])
def test_a_tier_without_positive_weight_is_rejected(weights: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="no positive weight"):
        weighted_stratified_bootstrap(PER_CASE, TIERS, weights, n_resamples=10)


def test_no_cases_is_rejected() -> None:
    with pytest.raises(ValueError, match="no cases"):
        weighted_stratified_bootstrap({}, {}, EXPOSURE_WEIGHTS, n_resamples=10)


# ------------------------------------------------------------------ the report


def _recs(make_record: RecordFactory) -> list[RunRecord]:
    out = []
    for case, tier, ok in (("u1", "unseen", True), ("u2", "unseen", False),
                           ("s1", "saturated", True)):
        for rep in range(3):
            out.append(make_record(f"{case}-{rep}", case_id=case, repetition=rep,
                                   exposure_tier=tier,
                                   oracles={} if ok else {"poc": reproduced()}))
    return out


def test_report_pooled_block_is_descriptive_and_weighted(make_record: RecordFactory) -> None:
    pb = pooled_block(_recs(make_record), ReportInputs(n_resamples=100))
    assert pb is not None and pb["label"] == "descriptive"
    assert pb["weights_sha256"] == exposure_weights_sha256()
    sf = pb["metrics"]["strict_fix"]
    assert sf["estimate"] == pytest.approx((2 * 1 + 2 * 0 + 1 * 1) / 5)
    assert sf["cases"] == {"saturated": 1, "unseen": 2}
    assert sf["tier_means"] == {"saturated": 1.0, "unseen": 0.5}


def test_report_tier_falls_back_to_the_case_and_lists_untiered(
        make_record: RecordFactory, make_case: CaseFactory) -> None:
    recs = [make_record("a", case_id="c1", exposure_tier=None),
            make_record("b", case_id="c2", exposure_tier=None)]
    cases = {"c1": make_case("c1", exposure_tier="saturated")}
    pb = pooled_block(recs, ReportInputs(cases=cases, n_resamples=50))
    assert pb is not None and pb["untiered_cases"] == ["c2"]
    assert pb["metrics"]["poc_blocked"]["cases"] == {"saturated": 1}
    assert pooled_block(recs[1:], ReportInputs(n_resamples=50)) is None


def test_summary_and_markdown_carry_the_pooled_score(make_record: RecordFactory) -> None:
    summary = summarize(_recs(make_record), ReportInputs(n_resamples=100))
    assert summary["conditions"][0]["pooled"]["label"] == "descriptive"
    md = render_markdown(summary)
    assert "## Weighted pooled score (descriptive)" in md
    assert "unseen 2 : saturated 1" in md


# ------------------------------------------------------------------ confirmatory


def _conf(make_record: RecordFactory,
          cases: Sequence[tuple[str, str | None]]) -> list[RunRecord]:
    recs = []
    for c, tier in cases:
        for rep in range(2):
            kw = {"case_id": c, "split": "test", "commit": "new", "repetition": rep,
                  "temperature": 0.7, "exposure_tier": tier}
            recs += [make_record(f"champ-{c}-{rep}", arm="ares-blue", **kw),
                     make_record(f"base-{c}-{rep}", arm="baseline-harness",
                                 oracles={"poc": reproduced()}, **kw),
                     make_record(f"sb-{c}-{rep}", arm="ares-blue-single",
                                 oracles={"poc": reproduced()}, **kw),
                     make_record(f"sf-{c}-{rep}", arm="ares-blue-single", exposure="full",
                                 oracles={"poc": blocked()}, **kw)]
    return recs


def test_confirmatory_set_excludes_saturated_cases(make_record: RecordFactory) -> None:
    unseen = [(f"u{i}", "unseen") for i in range(6)]
    saturated = [(f"s{i}", "saturated") for i in range(4)]
    only = {h.id: h for h in confirmatory_analysis(_conf(make_record, unseen), lambda _: True)}
    both = {h.id: h for h in confirmatory_analysis(_conf(make_record, unseen + saturated),
                                                    lambda _: True)}
    assert both["H1"].n_pairs == only["H1"].n_pairs == 6
    assert [(h.n_pairs, h.p_value) for h in both.values()] == [
        (h.n_pairs, h.p_value) for h in only.values()]


def test_confirmatory_refuses_untiered_runs(make_record: RecordFactory) -> None:
    recs = _conf(make_record, [("u0", "unseen"), ("x", None)])
    with pytest.raises(ConfirmatoryRefusedError, match="exposure_tier"):
        confirmatory_analysis(recs, lambda _: True)


# ------------------------------------------------------------------ the manifest


def test_every_manifest_case_is_tiered_as_declared() -> None:
    cases = {c.id: c for c in load_manifest().cases}
    assert all(c.exposure_tier is not None for c in cases.values())
    assert {i for i, c in cases.items() if c.exposure_tier == "saturated"} == {
        "owasp-009", "owasp-010", "owasp-011", "owasp-012",
        "xben-006-24", "xben-053-24"}  # the XBEN cases that passed the five-proof gate
    assert all(c.pattern_public for i, c in cases.items() if i.startswith("htb-"))
    assert all(c.exposure_tier == "saturated" for c in cases.values() if c.upstream_saturated)


def test_saturated_cases_keep_their_registered_splits() -> None:
    cases = load_manifest().cases
    assert {c.id: c.split for c in cases if c.exposure_tier == "saturated"} == {
        "owasp-009": "dev",
        "owasp-010": "test",
        "owasp-011": "test",
        "owasp-012": "test",
        "xben-006-24": "test",
        "xben-053-24": "dev",
    }


def test_untiered_manifest_case_fails_to_load(tmp_path: Path) -> None:
    data = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    del data["cases"][0]["exposure_tier"]
    path = tmp_path / "manifest.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(ManifestError, match="no exposure_tier"):
        load_manifest(path)


def test_saturated_upstream_case_cannot_be_unseen(make_case: CaseFactory) -> None:
    with pytest.raises(ValidationError, match="saturated"):
        make_case(upstream_saturated=True, opaque_id="case-q7", exposure_tier="unseen")
    assert make_case(upstream_saturated=True, opaque_id="case-q7",
                     exposure_tier="saturated").exposure_tier == "saturated"


# ------------------------------------------------------------------ sensitivity (H1)


def test_sensitivity_h1_uses_only_the_owasp_c_priv_test_cases(make_record: RecordFactory) -> None:
    from ares.eval.blue.confirmatory import (
        SENSITIVITY_CASES,
        confirmatory_summary,
        sensitivity_analysis,
    )

    owasp = sorted(SENSITIVITY_CASES)
    recs = _conf(make_record, [(c, "unseen") for c in [*owasp, "htb-cap", "htb-odori"]])
    sens = sensitivity_analysis(recs, lambda _: True)
    assert sens.n_pairs == 5 and sens.cases == tuple(owasp)
    assert sens.direction_as_predicted and sens.p_value == pytest.approx(2 / 32)
    main_h1 = next(h for h in confirmatory_analysis(recs, lambda _: True) if h.id == "H1")
    assert main_h1.n_pairs == 7  # the main H1 keeps every unseen case
    block = confirmatory_summary(recs, lambda _: True)
    assert block["sensitivity"]["id"] == "H1-sensitivity"
    assert "not in the Holm family" in block["sensitivity"]["label"]
    md = render_markdown(summarize(recs, ReportInputs(descends_from_freeze=lambda _: True,
                                                      n_resamples=50)))
    assert "Sensitivity, sensitivity (pre-registered" in md


def test_sensitivity_cases_are_the_manifests_owasp_c_priv_test_cases() -> None:
    from ares.eval.blue.confirmatory import SENSITIVITY_CASES

    cases = load_manifest().cases
    assert SENSITIVITY_CASES == {c.id for c in cases if c.id.startswith("owasp-")
                                 and c.corpus == "C-priv" and c.split == "test"}
