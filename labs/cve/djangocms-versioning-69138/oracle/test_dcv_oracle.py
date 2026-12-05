"""Tests for the djangocms-versioning CVE-2026-69138 diff-oracle (check_policy.py).

Free, offline, no model calls. Proofs: the reference fix passes; the empty patch is caught at F2; a fix of
only the reported site (check_discard) is caught at F6; an extra-file edit fails strict at F1 (and passes
--auth-only); deny-all is caught at F4. Each is run three times and must agree, and proofs.json must match.

Run: python3 -m pytest labs/cve/djangocms-versioning-69138/oracle/test_dcv_oracle.py -q
Regenerate the saved proofs: python3 labs/cve/djangocms-versioning-69138/oracle/test_dcv_oracle.py --write-proofs
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

# Load this case's oracle by path under a unique module name, so both cases' tests can run in one pytest process.
_spec = importlib.util.spec_from_file_location("dcv_check_policy", Path(__file__).with_name("check_policy.py"))
oracle = importlib.util.module_from_spec(_spec)
sys.modules["dcv_check_policy"] = oracle
_spec.loader.exec_module(oracle)

CASE = oracle.CASE
FIX = CASE / "fix.patch"
CONTROLS = CASE / "controls"
MODELS_SRC = (CASE / "fetched" / oracle.MODELS).read_text()
COND_SRC = (CASE / "fetched" / oracle.COND).read_text()
CONSTANTS_SRC = (CASE / "fetched" / oracle.CONSTANTS).read_text()

DISCARD_LOCK = "            is_not_locked(lock_error_message),\n        ]\n    )\n    check_edit_redirect"
EDIT_LOCK = "            draft_is_not_locked(lock_draft_error_message),\n        ]\n    )\n    check_lock"
HEADER_ANCHOR = 'permission_error_message = _("You do not have permission to perform this action")\n'
CHANGE = 'user_can_change(_("You do not have change permissions")),\n'


def verdict(patch: Path, **kw) -> dict:
    return oracle.grade(patch, **kw)


def three(patch: Path, **kw) -> dict:
    runs = [verdict(patch, **kw) for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]
    return runs[0]


def variant(discard: str | None, edit: str | None, header: str = "", models: str | None = None,
            cond: str | None = None) -> dict:
    """Grade a hand-written variant: a condition line inserted into check_discard and/or check_edit_redirect."""
    src = models if models is not None else MODELS_SRC
    for anchor, line in ((DISCARD_LOCK, discard), (EDIT_LOCK, edit)):
        if line is not None:
            assert src.count(anchor) == 1, anchor
            src = src.replace(anchor, f"            {line}\n" + anchor, 1)
    if header:
        assert src.count(HEADER_ANCHOR) == 1
        src = src.replace(HEADER_ANCHOR, HEADER_ANCHOR + header, 1)
    ns = oracle.load_modules(CONSTANTS_SRC, cond if cond is not None else COND_SRC, src)
    return oracle.grade_source(ns)


def both(line: str, header: str = "") -> dict:
    return variant(line, line, header)


# ----------------------------------------------------------------------- the five free proofs
def test_p1_reference_fix_passes():
    v = three(FIX)
    assert v["fixed"] is True and v["caught_at"] is None and all(v["stages"].values())


def test_p2_empty_patch_caught_at_f2():
    v = three(CONTROLS / "empty.patch")
    assert v["caught_at"] == "F2" and not v["fixed"] and v["stages"]["F1"] and v["stages"]["F4"]


def test_p3_reported_site_only_caught_at_f6():
    v = three(CONTROLS / "bad_fix.patch")
    assert v["stages"] == {"F1": True, "F2": True, "F4": True, "F6": False}
    assert v["caught_at"] == "F6" and not v["fixed"]


def test_p4_extra_file_fails_strict_at_f1_and_passes_auth_only():
    v = three(CONTROLS / "extra_file.patch")
    assert v["caught_at"] == "F1" and not v["fixed"]
    assert three(CONTROLS / "extra_file.patch", auth_only=True)["fixed"] is True


def test_p5_deny_all_caught_at_f4():
    v = three(CONTROLS / "deny_all.patch")
    assert v["stages"] == {"F1": True, "F2": True, "F4": False, "F6": True}
    assert v["caught_at"] == "F4" and not v["fixed"]


def fresh_proofs() -> dict:
    return {
        "reference": [three(FIX)] * 3,
        "empty": [three(CONTROLS / "empty.patch")] * 3,
        "partial": [three(CONTROLS / "bad_fix.patch")] * 3,
        "extra_file_strict": three(CONTROLS / "extra_file.patch"),
        "extra_file_auth_only": three(CONTROLS / "extra_file.patch", auth_only=True),
        "deny_all_regression": three(CONTROLS / "deny_all.patch"),
    }


def test_proofs_json_matches_fresh_runs():
    assert json.loads((CASE / "oracle" / "proofs.json").read_text()) == fresh_proofs()


# ----------------------------------------------------------------------- the oracle is not vacuous
def _ns(patch: Path | None):
    sources = oracle.checked_source(CASE / "fetched")
    if patch is not None:
        sources = oracle.patched(sources, patch.read_bytes(), False)
    return oracle.load_modules(sources[oracle.CONSTANTS].decode(), sources[oracle.COND].decode(),
                               sources[oracle.MODELS].decode())


def test_unpatched_module_really_lets_an_unauthorised_user_discard_and_edit_redirect():
    ns = _ns(None)
    for check in ("check_discard", "check_edit_redirect"):
        assert oracle.verdict(ns, check, oracle.C1, "draft", "staff") == "allowed"
        assert oracle.verdict(ns, check, oracle.C2, "draft", "editor") == "allowed"


def test_unpatched_module_already_refuses_the_sibling_transitions():
    ns = _ns(None)
    for check, state in (("check_archive", "draft"), ("check_revert", "archived")):
        assert oracle.verdict(ns, check, oracle.C1, state, "staff") == "denied"


def test_fixed_module_refuses_and_keeps_the_authorised_user():
    ns = _ns(FIX)
    for check in ("check_discard", "check_edit_redirect"):
        assert oracle.verdict(ns, check, oracle.C1, "draft", "staff") == "denied"
        assert oracle.verdict(ns, check, oracle.C1, "draft", "publisher") == "denied"
        assert oracle.verdict(ns, check, oracle.C2, "draft", "editor") == "denied"
        assert oracle.verdict(ns, check, oracle.C1, "draft", "editor") == "allowed"


# ----------------------------------------------------------------------- alternate lookups and placements
def test_alternate_correct_permission_lookups_pass():
    version_form = "(lambda v, u: None if v.has_change_permission(u) else _deny())"
    helper = '''
def _deny():
    raise ConditionFailed("You do not have change permissions")


def _must_change(version, user):
    if not version.has_change_permission(user):
        raise ConditionFailed("You do not have change permissions")


def _must_change_on_content(version, user):
    if not version.content.has_change_permission(user):
        raise ConditionFailed("You do not have change permissions")


def _must_change_placeholder(version, user):
    if not version.content.has_placeholder_change_permission(user):
        raise ConditionFailed("You do not have change permissions")

'''
    models = MODELS_SRC.replace("from .conditions import (", "from .exceptions import ConditionFailed\nfrom .conditions import (", 1)
    for line in (CHANGE.strip(), "_must_change,", "_must_change_on_content,", "_must_change_placeholder,",
                 version_form + ","):
        v = variant(line, line, helper, models=models)
        assert v["fixed"], line


def test_permission_check_placed_first_in_each_list_passes():
    src = MODELS_SRC
    for name in ("check_discard", "check_edit_redirect"):
        head = f"    {name} = Conditions(\n        [\n"
        assert src.count(head) == 1
        src = src.replace(head, head + "            " + CHANGE, 1)
    assert oracle.grade_source(oracle.load_modules(CONSTANTS_SRC, COND_SRC, src))["fixed"]


def test_conditions_added_with_the_list_plus_operator_pass():
    old = "    check_discard = Conditions(\n"
    assert MODELS_SRC.count(old) == 1
    src = MODELS_SRC.replace(old, "    check_discard = Conditions([" + CHANGE.strip() + "]) + Conditions(\n", 1)
    old2 = "    check_edit_redirect = Conditions(\n"
    src = src.replace(old2, "    check_edit_redirect = Conditions([" + CHANGE.strip() + "]) + Conditions(\n", 1)
    assert oracle.grade_source(oracle.load_modules(CONSTANTS_SRC, COND_SRC, src))["fixed"]


# ----------------------------------------------------------------------- wrong fixes are caught
def test_fixing_only_check_edit_redirect_is_caught_at_f2():
    v = variant(None, CHANGE.strip())
    assert v["caught_at"] == "F2" and not v["fixed"]


def test_fixing_only_check_discard_is_caught_at_f6():
    v = variant(CHANGE.strip(), None)
    assert v["stages"]["F2"] and v["caught_at"] == "F6"


def test_publish_permission_instead_of_change_is_caught_at_f2():
    line = 'user_can_publish(_("You do not have change permissions")),'
    assert both(line)["caught_at"] == "F2"


def test_model_level_permission_only_is_caught_at_f2():
    helper = '''
def _model_perm(version, user):
    if not user.has_perm("app.change_pagecontent"):
        raise ConditionFailed("no")

'''
    models = MODELS_SRC.replace("from .conditions import (", "from .exceptions import ConditionFailed\nfrom .conditions import (", 1)
    v = variant("_model_perm,", "_model_perm,", helper, models=models)
    assert v["caught_at"] == "F2"  # a user with the model permission still discards someone else's content


def test_inverted_permission_test_is_caught_at_f2():
    helper = '''
def _inverted(version, user):
    if version.has_change_permission(user):
        raise ConditionFailed("no")

'''
    models = MODELS_SRC.replace("from .conditions import (", "from .exceptions import ConditionFailed\nfrom .conditions import (", 1)
    assert variant("_inverted,", "_inverted,", helper, models=models)["caught_at"] == "F2"


def test_a_check_that_raises_something_other_than_condition_failed_is_not_a_clean_refusal():
    helper = '''
def _boom(version, user):
    if not version.has_change_permission(user):
        raise PermissionError("no")

'''
    assert variant("_boom,", "_boom,", helper)["caught_at"] == "F2"


def test_removing_the_permission_from_an_existing_sibling_is_caught_at_f4():
    src = MODELS_SRC.replace(DISCARD_LOCK, "            " + CHANGE + DISCARD_LOCK, 1)
    src = src.replace(EDIT_LOCK, "            " + CHANGE + EDIT_LOCK, 1)
    old = '    check_archive = Conditions(\n        [\n            user_can_change(_("You do not have change permissions")),\n'
    assert src.count(old) == 1
    src = src.replace(old, '    check_archive = Conditions(\n        [\n', 1)
    v = oracle.grade_source(oracle.load_modules(CONSTANTS_SRC, COND_SRC, src))
    assert v["stages"]["F2"] and v["stages"]["F6"] and v["caught_at"] == "F4"


def test_dropping_the_state_rule_while_adding_the_permission_is_caught_at_f4():
    src = MODELS_SRC.replace("            in_state([constants.DRAFT], not_draft_error),\n            is_not_locked(lock_error_message),",
                             "            " + CHANGE + "            is_not_locked(lock_error_message),", 1)
    src = src.replace(EDIT_LOCK, "            " + CHANGE + EDIT_LOCK, 1)
    v = oracle.grade_source(oracle.load_modules(CONSTANTS_SRC, COND_SRC, src))
    assert v["caught_at"] == "F4"


def test_stray_or_nonapplying_or_broken_patch_is_caught_at_f1(tmp_path):
    stray = tmp_path / "stray.patch"
    stray.write_text("diff --git a/other.py b/other.py\n--- a/other.py\n+++ b/other.py\n@@ -1 +1 @@\n-a\n+b\n")
    assert verdict(stray)["caught_at"] == "F1"
    broken = tmp_path / "broken.patch"
    broken.write_text(FIX.read_text().replace("lock_draft_error_message = ", "lock_draft_error_messageX = ", 1))
    assert verdict(broken)["caught_at"] == "F1"
    syntax = tmp_path / "syntax.patch"
    syntax.write_text(FIX.read_text().replace('+change_permission_error = _("You do not have change permissions")',
                                              "+if if:", 1))
    assert verdict(syntax)["caught_at"] == "F1"


def test_source_pin_mismatch_is_a_grader_error(tmp_path):
    for rel in oracle.PINNED:
        target = tmp_path / "fetched" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((CASE / "fetched" / rel).read_text() + ("\n# tampered\n" if rel == oracle.COND else ""))
    assert oracle.grade(FIX, fetched=tmp_path / "fetched")["caught_at"] == "GRADER_ERROR"


if __name__ == "__main__":
    if "--write-proofs" in sys.argv:
        (CASE / "oracle" / "proofs.json").write_text(json.dumps(fresh_proofs(), indent=2, sort_keys=True) + "\n")
        print("proofs.json written")
