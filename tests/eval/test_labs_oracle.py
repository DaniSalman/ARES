"""Oracle parser (task 5.2): no subprocess involved."""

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
