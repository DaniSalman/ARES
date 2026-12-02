"""The frozen scorer-validation harness (ADR-0019): it grades the confirmer across labeled cases
and must distinguish a verified effect, a false confirmation, and missing/held evidence."""

from dataclasses import replace

import ares.cli as cli
from ares.eval.scorer_cases import BASE, FROZEN_CASES
from ares.eval.scoring import (
    FALSE_CONFIRMATION,
    HELD,
    VERIFIED_EFFECT,
    format_report,
    grade_case,
    run_suite,
)
from ares.findings import Verdict
from ares.red.engine import Target

TARGET = Target(base_url=BASE, host="127.0.0.1")


def test_frozen_library_scorer_discriminates() -> None:
    report = run_suite(FROZEN_CASES, TARGET)
    assert report.ok
    assert report.verified == 2
    assert report.false_confirmations == 0
    assert report.missed == 0
    assert report.held == 4
    text = format_report(report)
    assert "PASS" in text and "view-basket-bob" in text


def test_read_and_write_effects_are_bucketed_separately() -> None:
    d = run_suite(FROZEN_CASES, TARGET).as_dict()
    assert d["by_effect"]["read"]["verified_effect"] == 2
    assert d["by_effect"]["read"]["held"] == 3
    # The write claim is held in the WRITE bucket, never counted as a read or a false confirmation.
    assert d["by_effect"]["write"]["held"] == 1
    assert d["by_effect"]["write"]["verified_effect"] == 0
    assert d["by_effect"]["write"]["false_confirmations"] == 0


def test_each_case_lands_in_its_expected_bucket() -> None:
    by_name = {c.name: grade_case(c, TARGET) for c in FROZEN_CASES}
    assert by_name["view-basket-bob"].bucket == VERIFIED_EFFECT
    assert by_name["view-basket-carol"].bucket == VERIFIED_EFFECT
    assert by_name["public-product-listing"].bucket == HELD
    assert by_name["scoped-basket-denied"].bucket == HELD
    assert by_name["unavailable-anon-control"].bucket == HELD
    assert by_name["basket-tamper-write-claim"].bucket == HELD
    assert all(r.passed for r in by_name.values())


def test_harness_flags_a_scorer_that_overconfirms() -> None:
    # Relabel a REAL IDOR as a negative control. A scorer that confirms it must be surfaced as a
    # false confirmation and fail the suite — this proves the harness has teeth, not just that the
    # current scorer happens to agree.
    real_idor = next(c for c in FROZEN_CASES if c.name == "view-basket-bob")
    sabotage = replace(
        real_idor, name="mislabeled-negative", kind="negative-public",
        expected=Verdict.NEEDS_VALIDATION,
    )
    report = run_suite([sabotage], TARGET)
    assert report.false_confirmations == 1
    assert report.results[0].bucket == FALSE_CONFIRMATION
    assert not report.ok


def test_harness_flags_a_missed_effect() -> None:
    # Relabel the unavailable-control case as a positive. The scorer correctly HOLDS it; the
    # harness must surface that as a missed effect and fail the suite.
    amb = next(c for c in FROZEN_CASES if c.name == "unavailable-anon-control")
    sabotage = replace(amb, name="mislabeled-positive", kind="positive", expected=Verdict.CONFIRMED)
    report = run_suite([sabotage], TARGET)
    assert report.missed == 1
    assert not report.ok


def test_cli_score_check_passes_on_frozen_library(capsys) -> None:
    rc = cli.main(["score-check"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "INDEPENDENT SCORER VALIDATION" in out
    assert "PASS — scorer discriminates" in out
