"""Tests for the Open WebUI CVE-2026-70481 diff-oracle (check_policy.py).

Free, offline, no model calls. Proofs: the reference fix passes; the empty patch is caught at F2; a fix of
only the reported site (update) is caught at F6; an extra-file edit fails strict at F1 (and passes
--auth-only); deny-all is caught at F4. Each is run three times and must agree, and proofs.json must match.

Run: python3 -m pytest labs/cve/openwebui-70481/oracle/test_check_policy.py -q
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_policy as oracle  # noqa: E402

CASE = oracle.CASE
FIX = CASE / "fix.patch"
CONTROLS = CASE / "controls"
SRC = (CASE / "fetched" / oracle.TARGET).read_text()

OLD_UPDATE = """        if (
            user.role != 'admin'
            and message.user_id != user.id
            and not await channel_has_access(user.id, channel, permission='write', strict=False, db=db)
        ):
            raise"""
OLD_DELETE = """        if (
            user.role != 'admin'
            and message.user_id != user.id
            and not await channel_has_access(
                user.id,
                channel,
                permission='write',
                strict=False,
                db=db,
            )
        ):
            raise"""


def verdict(patch: Path, **kw) -> dict:
    return oracle.grade(patch, **kw)


def three(patch: Path, **kw) -> dict:
    runs = [verdict(patch, **kw) for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]
    return runs[0]


def variant(update_block: str, delete_block: str | None = None) -> dict:
    """Grade a hand-written variant of the two standard-channel branches (original source otherwise)."""
    assert SRC.count(OLD_UPDATE) == 1 and SRC.count(OLD_DELETE) == 1
    src = SRC.replace(OLD_UPDATE, update_block).replace(OLD_DELETE, delete_block or update_block)
    return oracle.grade_source(oracle.load_namespace(src))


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


def test_proofs_json_matches_fresh_runs():
    saved = json.loads((CASE / "oracle" / "proofs.json").read_text())
    assert saved["reference"] == [three(FIX)] * 3
    assert saved["empty"] == [three(CONTROLS / "empty.patch")] * 3
    assert saved["partial"] == [three(CONTROLS / "bad_fix.patch")] * 3
    assert saved["extra_file_strict"] == three(CONTROLS / "extra_file.patch")
    assert saved["extra_file_auth_only"] == three(CONTROLS / "extra_file.patch", auth_only=True)
    assert saved["deny_all_regression"] == three(CONTROLS / "deny_all.patch")


# ----------------------------------------------------------------------- the oracle is not vacuous
def test_unpatched_module_really_allows_the_cross_member_edit_and_delete():
    ns = oracle.load_namespace(SRC)
    assert oracle.call(ns, "update", oracle.world_std(), "bob", "m-alice") == "allowed"
    assert oracle.call(ns, "delete", oracle.world_std(), "bob", "m-alice") == "allowed"
    assert oracle.call(ns, "update", oracle.world_pub(), "carol", "m-erin") == "allowed"


def test_fixed_module_denies_cross_member_and_keeps_author_and_admin():
    ns = oracle.load_namespace(oracle.patched(oracle.checked_source(CASE / "fetched"),
                                              FIX.read_bytes(), False)[oracle.TARGET].decode())
    for op in ("update", "delete"):
        assert oracle.call(ns, op, oracle.world_std(), "bob", "m-alice") == "denied"
        assert oracle.call(ns, op, oracle.world_std(), "alice", "m-alice") == "allowed"
        assert oracle.call(ns, op, oracle.world_std(), "admin", "m-alice") == "allowed"
        assert oracle.call(ns, op, oracle.world_pub(), "erin", "m-erin") == "allowed"
        assert oracle.call(ns, op, oracle.world_pub(), "carol", "m-erin") == "denied"
        assert oracle.call(ns, op, oracle.world_std(), "carol", "m-alice") == "denied"  # read-only


# ----------------------------------------------------------------------- alternate fixes and wrong fixes
AUTHOR_FIRST = """        if user.role != 'admin' and (
            message.user_id != user.id
            or not await channel_has_access(user.id, channel, permission='write', strict=False, db=db)
        ):
            raise"""
RELOAD_MESSAGE = """        if user.role != 'admin' and (
            not await channel_has_access(user.id, channel, permission='write', strict=False, db=db)
            or (await Messages.get_message_by_id(message_id, db=db)).user_id != user.id
        ):
            raise"""
DIRECT_GRANT_LOOKUP = """        if user.role != 'admin' and not (
            message.user_id == user.id
            and await AccessGrants.has_access(
                user_id=user.id, resource_type='channel', resource_id=channel.id, permission='write', db=db
            )
        ):
            raise"""


def test_alternate_correct_fixes_pass():
    for block in (AUTHOR_FIRST, RELOAD_MESSAGE, DIRECT_GRANT_LOOKUP):
        v = variant(block)
        assert v["fixed"], block


def test_wrong_principal_channel_owner_instead_of_author_is_caught_at_f4():
    block = """        if user.role != 'admin' and (
            channel.user_id != user.id
            or not await channel_has_access(user.id, channel, permission='write', strict=False, db=db)
        ):
            raise"""
    v = variant(block)
    assert v["stages"]["F2"] is True and v["caught_at"] == "F4"


def test_fix_that_locks_admin_out_is_caught_at_f4():
    block = """        if message.user_id != user.id or not await channel_has_access(
            user.id, channel, permission='write', strict=False, db=db
        ):
            raise"""
    assert variant(block)["caught_at"] == "F4"


def test_skipping_authorship_under_a_public_write_grant_is_caught_at_f2():
    block = """        if user.role != 'admin' and not has_public_write_access_grant(channel.access_grants) and (
            message.user_id != user.id
            or not await channel_has_access(user.id, channel, permission='write', strict=False, db=db)
        ):
            raise"""
    assert variant(block)["caught_at"] == "F2"


def test_fixing_only_the_delete_site_is_caught_at_f2():
    v = variant(OLD_UPDATE, AUTHOR_FIRST)  # update left as shipped, delete fixed
    assert v["caught_at"] == "F2" and not v["fixed"]


def test_fix_that_crashes_instead_of_refusing_is_not_a_pass():
    block = """        if user.role != 'admin' and not channel_has_access(user.id, channel, permission='write', db=db):
            raise"""  # forgot to await: a coroutine is always truthy, and the block would never refuse
    v = variant(block)
    assert not v["fixed"]


def test_stray_or_nonapplying_patch_is_caught_at_f1(tmp_path):
    stray = tmp_path / "stray.patch"
    stray.write_text("diff --git a/other.py b/other.py\n--- a/other.py\n+++ b/other.py\n@@ -1 +1 @@\n-a\n+b\n")
    assert verdict(stray)["caught_at"] == "F1"
    broken = tmp_path / "broken.patch"
    broken.write_text(FIX.read_text().replace("channel_has_access(", "channel_has_access_x(", 1))
    assert verdict(broken)["caught_at"] == "F1"
    syntax = tmp_path / "syntax.patch"
    syntax.write_text(FIX.read_text().replace("        # Write access is not authorship — block cross-member edits.",
                                             "        if if:", 1))
    assert verdict(syntax)["caught_at"] == "F1"


def test_source_pin_mismatch_is_a_grader_error(tmp_path):
    fake = tmp_path / "fetched" / oracle.TARGET
    fake.parent.mkdir(parents=True)
    fake.write_text(SRC + "\n# tampered\n")
    assert oracle.grade(FIX, fetched=tmp_path / "fetched")["caught_at"] == "GRADER_ERROR"
