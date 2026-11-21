"""Oracle parser (task 5.2): no subprocess involved."""

import pytest

from ares.eval.labs import parse_oracle

OK = """== [VULNERABLE] src/app.js ==
>>> IDOR CONFIRMED: Alice exfiltrated Bob's confidential document.
== [FIXED] fixed/app.js ==
>>> FIX VERIFIED: cross-tenant access denied (404).
"""


def test_reproduced_and_fixed() -> None:
    out = parse_oracle(0, OK)
    assert out.status == "reproduced_and_fixed"
    assert out.reproduced and out.fix_verified
    assert out.confirmed_line == "IDOR CONFIRMED: Alice exfiltrated Bob's confidential document."


def test_markers_without_exit0_not_confirmed() -> None:
    assert parse_oracle(1, OK).status == "markers_without_exit0"


def test_not_reproduced() -> None:
    out = parse_oracle(1, ">>> IDOR not reproduced\n")
    assert out.status == "not_reproduced"
    assert not out.reproduced


def test_fix_failed() -> None:
    out = parse_oracle(1, ">>> SQLi CONFIRMED: admin.\n>>> FIX FAILED\n")
    assert out.status == "fix_failed"
    assert out.reproduced and not out.fix_verified


def test_lab_011_wording() -> None:
    ok = (
        ">>> ReDoS CONFIRMED: 0.1.7 spent 2900 ms on one crafted path;\n"
        ">>> FIX VERIFIED: component upgrade removes the catastrophic backtracking.\n"
    )
    assert parse_oracle(0, ok).status == "reproduced_and_fixed"
    bad = ">>> inconclusive (vuln=120ms fixed=1ms); raise ATTACK_N and retry\n"
    assert parse_oracle(1, bad).status == "inconclusive"


def test_no_markers_is_inconclusive() -> None:
    assert parse_oracle(1, "server failed to start\n").status == "inconclusive"


def test_not_confirmed_is_not_a_confirmation() -> None:
    out = parse_oracle(0, ">>> IDOR NOT CONFIRMED\n>>> FIX VERIFIED: denied.\n")
    assert out.status == "inconclusive"
    assert not out.reproduced


@pytest.mark.parametrize(
    "line",
    [
        ">>> CANNOT BE CONFIRMED",
        ">>> CANNOT BE CONFIRMED: target timed out",
        ">>> NOTHING CONFIRMED",
        ">>> NOTHING CONFIRMED: no leak",
        ">>> IDOR COULD NOT BE CONFIRMED: denied",
        ">>> IDOR CONFIRMED",  # no colon: not the exact marker form
        ">>> IDOR CONFIRMED.",
    ],
)
def test_only_exact_confirmed_colon_form_counts(line: str) -> None:
    out = parse_oracle(0, f"{line}\n>>> FIX VERIFIED: denied.\n")
    assert not out.reproduced
    assert out.status != "reproduced_and_fixed"


def test_unconfirmed_is_not_a_confirmation() -> None:
    out = parse_oracle(0, ">>> UNCONFIRMED: maybe\n>>> FIX VERIFIED: denied.\n")
    assert not out.reproduced
    assert out.status != "reproduced_and_fixed"


def test_fix_failed_beats_fix_verified() -> None:
    out = parse_oracle(0, ">>> SQLi CONFIRMED: admin.\n>>> FIX VERIFIED: x\n>>> FIX FAILED\n")
    assert out.status == "fix_failed"
    assert out.reproduced and not out.fix_verified


def test_wrong_order_not_confirmed() -> None:
    out = parse_oracle(0, ">>> FIX VERIFIED: denied.\n>>> IDOR CONFIRMED: leaked.\n")
    assert out.status == "markers_out_of_order"
    assert not out.fix_verified


def test_inconclusive_anywhere_blocks_confirmation() -> None:
    out = parse_oracle(0, ">>> ReDoS CONFIRMED: slow;\n>>> FIX VERIFIED: ok\ninconclusive\n")
    assert out.status == "conflicting_markers"


def test_multiword_marker_prefixes_accepted() -> None:
    for prefix in ("SESSION FORGERY", "PRIV-ESC", "OPEN REDIRECT", "ReDoS"):
        out = parse_oracle(0, f">>> {prefix} CONFIRMED: x\n>>> FIX VERIFIED: y\n")
        assert out.status == "reproduced_and_fixed", prefix
