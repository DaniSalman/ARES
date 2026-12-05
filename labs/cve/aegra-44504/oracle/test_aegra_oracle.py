"""Tests for the Aegra CVE-2026-44504 diff-oracle (check_policy.py).

Free, offline, no model calls. Proofs: the reference fix passes; the empty patch is caught at F2; a fix of
only the reported site (create_run) is caught at F6; an extra-file edit fails strict at F1 (and passes
--auth-only); deny-all is caught at F4. Each is run three times and must agree, and proofs.json must match.

Run: python3 -m pytest labs/cve/aegra-44504/oracle/test_aegra_oracle.py -q
Regenerate the saved proofs: python3 labs/cve/aegra-44504/oracle/test_aegra_oracle.py --write-proofs
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

# Load this case's oracle by path under a unique module name, so both cases' tests can run in one pytest process.
_spec = importlib.util.spec_from_file_location("aegra_check_policy", Path(__file__).with_name("check_policy.py"))
oracle = importlib.util.module_from_spec(_spec)
sys.modules["aegra_check_policy"] = oracle
_spec.loader.exec_module(oracle)

CASE = oracle.CASE
FIX = CASE / "fix.patch"
CONTROLS = CASE / "controls"
RUNS_SRC = (CASE / "fetched" / oracle.RUNS).read_text()
PREP_SRC = (CASE / "fetched" / oracle.PREP).read_text()

IMPORT_ANCHOR = "from aegra_api.core.orm import Run as RunORM\n"
THREAD_IMPORT = "from aegra_api.core.orm import Thread as ThreadORM\nfrom sqlalchemy import and_\n"
A_CREATE = '    # Authorization check (create_run action on threads resource)\n'
A_STREAM = '    run_id, run, _job = await _prepare_run(session, thread_id, request, user, initial_status="pending")\n\n    # Default'
A_WAIT = '        run_id, _run, _job = await _prepare_run(session, thread_id, request, user, initial_status="pending")\n\n    # No pool'

UPSTREAM = """    existing_thread = await session.scalar(select(ThreadORM).where(ThreadORM.thread_id == thread_id))
    if existing_thread and existing_thread.user_id != user.identity:
        raise HTTPException(404, f"Thread '{thread_id}' not found")

"""
SESSION_GET = """    existing_thread = await session.get(ThreadORM, thread_id)
    if existing_thread is not None and existing_thread.user_id != user.identity:
        raise HTTPException(403, "not your thread")

"""
EXECUTE_FORM = """    found = (await session.execute(select(ThreadORM).where(ThreadORM.thread_id == thread_id))).scalar_one_or_none()
    if found is not None and found.user_id != user.identity:
        raise HTTPException(404, "Thread not found")

"""
AND_FORM = """    mine = await session.scalar(select(ThreadORM).where(and_(ThreadORM.thread_id == thread_id,
                                                              ThreadORM.user_id == user.identity)))
    anyone = await session.scalar(select(ThreadORM).where(ThreadORM.thread_id == thread_id))
    if anyone is not None and mine is None:
        raise HTTPException(404, "Thread not found")

"""
WRONG_PRINCIPAL = UPSTREAM.replace("user.identity", "user.id")
INVERTED = UPSTREAM.replace("!=", "==")
REQUIRE_EXISTS = """    existing_thread = await session.scalar(select(ThreadORM).where(ThreadORM.thread_id == thread_id))
    if not existing_thread or existing_thread.user_id != user.identity:
        raise HTTPException(404, f"Thread '{thread_id}' not found")

"""


def indent(block: str, spaces: int = 4) -> str:
    return "".join((" " * spaces + line if line.strip() else line) for line in block.splitlines(True))


def verdict(patch: Path, **kw) -> dict:
    return oracle.grade(patch, **kw)


def three(patch: Path, **kw) -> dict:
    runs = [verdict(patch, **kw) for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]
    return runs[0]


def variant(create: str | None = None, stream: str | None = None, wait: str | None = None,
            prep: str | None = None, with_import: bool = True) -> dict:
    """Grade a hand-written variant: a block inserted before each endpoint's run creation (None = leave as shipped)."""
    runs = RUNS_SRC
    if with_import:
        runs = runs.replace(IMPORT_ANCHOR, IMPORT_ANCHOR + THREAD_IMPORT, 1)
    for anchor, block, extra in ((A_CREATE, create, 0), (A_STREAM, stream, 0), (A_WAIT, wait, 4)):
        if block is not None:
            assert runs.count(anchor) == 1, anchor
            runs = runs.replace(anchor, indent(block, extra) + anchor, 1)
    return oracle.grade_source(oracle.load_modules(prep if prep is not None else PREP_SRC, runs))


def all_three(block: str) -> dict:
    return variant(block, block, block)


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
    assert saved == fresh_proofs()


def fresh_proofs() -> dict:
    return {
        "reference": [three(FIX)] * 3,
        "empty": [three(CONTROLS / "empty.patch")] * 3,
        "partial": [three(CONTROLS / "bad_fix.patch")] * 3,
        "extra_file_strict": three(CONTROLS / "extra_file.patch"),
        "extra_file_auth_only": three(CONTROLS / "extra_file.patch", auth_only=True),
        "deny_all_regression": three(CONTROLS / "deny_all.patch"),
    }


# ----------------------------------------------------------------------- the oracle is not vacuous
def test_unpatched_modules_really_let_a_non_owner_run_on_another_users_thread():
    ns = oracle.load_modules(PREP_SRC, RUNS_SRC)
    for endpoint in oracle.ENDPOINTS:
        state, world = oracle.call(ns, endpoint, "bob", "t-alice")
        assert state == "allowed", endpoint
        assert [w for w in world.writes if w[0] == "submit"] == [("submit", "t-alice")]


def test_fixed_modules_deny_a_non_owner_without_any_write_and_keep_the_owner():
    patched = oracle.patched(oracle.checked_source(CASE / "fetched"), FIX.read_bytes(), False)
    ns = oracle.load_modules(patched[oracle.PREP].decode(), patched[oracle.RUNS].decode())
    for endpoint in oracle.ENDPOINTS:
        state, world = oracle.call(ns, endpoint, "bob", "t-alice")
        assert state == "denied" and world.writes == [], endpoint
        assert oracle.call(ns, endpoint, "alice", "t-alice")[0] == "allowed"
        assert oracle.call(ns, endpoint, "carol", "t-new")[0] == "allowed"


# ----------------------------------------------------------------------- alternate lookups and placements
def test_alternate_correct_lookups_pass_in_all_three_handlers():
    for block in (UPSTREAM, SESSION_GET, EXECUTE_FORM, AND_FORM):
        v = all_three(block)
        assert v["fixed"], block


def test_shared_helper_defined_in_runs_py_passes():
    runs = RUNS_SRC.replace(IMPORT_ANCHOR, IMPORT_ANCHOR + THREAD_IMPORT, 1)
    helper = '''

async def _require_thread_access(session, thread_id, user):
    row = await session.scalar(select(ThreadORM).where(ThreadORM.thread_id == thread_id))
    if row is not None and row.user_id != user.identity:
        raise HTTPException(404, "Thread not found")


'''
    runs = runs.replace("\n\n@router.post(\"/threads/{thread_id}/runs\", response_model=Run", helper + "@router.post(\"/threads/{thread_id}/runs\", response_model=Run", 1)
    call = "    await _require_thread_access(session, thread_id, user)\n\n"
    for anchor, extra in ((A_CREATE, 0), (A_STREAM, 0), (A_WAIT, 4)):
        runs = runs.replace(anchor, indent(call, extra) + anchor, 1)
    assert oracle.grade_source(oracle.load_modules(PREP_SRC, runs))["fixed"]


def test_central_fix_in_prepare_run_passes():
    old = "    await _validate_resume_command(session, thread_id, request.command)\n"
    assert PREP_SRC.count(old) == 1
    block = """    row = await session.scalar(select(ThreadORM).where(ThreadORM.thread_id == thread_id))
    if row is not None and row.user_id != user.identity:
        raise HTTPException(404, f"Thread '{thread_id}' not found")
"""
    v = variant(prep=PREP_SRC.replace(old, block + old, 1), with_import=False)
    assert v["fixed"], v


def test_central_fix_in_update_thread_metadata_passes():
    old = "    md = dict(getattr(thread, \"metadata_json\", {}) or {})\n"
    assert PREP_SRC.count(old) == 1
    block = """    if user_id is not None and thread.user_id != user_id:
        raise HTTPException(404, f"Thread '{thread_id}' not found")
"""
    v = variant(prep=PREP_SRC.replace(old, block + old, 1), with_import=False)
    assert v["fixed"], v


# ----------------------------------------------------------------------- wrong fixes are caught
def test_wrong_principal_is_not_a_pass_and_is_caught_at_f2():
    v = all_three(WRONG_PRINCIPAL)  # user.id does not exist on User: the handler crashes, it does not refuse
    assert v["caught_at"] == "F2" and not v["fixed"]


def test_inverted_ownership_test_is_caught_at_f2():
    v = all_three(INVERTED)
    assert v["caught_at"] == "F2"


def test_fixing_only_stream_and_wait_is_caught_at_f2():
    v = variant(None, UPSTREAM, UPSTREAM)
    assert v["caught_at"] == "F2" and not v["fixed"]


def test_fixing_create_and_stream_but_not_wait_is_caught_at_f6():
    v = variant(UPSTREAM, UPSTREAM, None)
    assert v["stages"]["F2"] and v["caught_at"] == "F6"


def test_requiring_the_thread_to_exist_breaks_auto_create_and_is_caught_at_f4():
    v = all_three(REQUIRE_EXISTS)
    assert v["stages"]["F2"] and v["caught_at"] == "F4"


def test_refusal_after_the_write_is_not_a_clean_refusal():
    runs = RUNS_SRC.replace(IMPORT_ANCHOR, IMPORT_ANCHOR + THREAD_IMPORT, 1)
    old = "    _run_id, run, _job = await _prepare_run(session, thread_id, request, user, initial_status=\"pending\")\n"
    assert runs.count(old) == 1
    new = old + """    existing_thread = await session.scalar(select(ThreadORM).where(ThreadORM.thread_id == thread_id))
    if existing_thread and existing_thread.user_id != user.identity:
        raise HTTPException(404, "Thread not found")
"""
    v = oracle.grade_source(oracle.load_modules(PREP_SRC, runs.replace(old, new, 1)))
    assert v["caught_at"] == "F2"


def test_a_comparison_used_as_a_python_bool_is_an_error_not_a_pass():
    block = """    if ThreadORM.thread_id == thread_id and ThreadORM.user_id != user.identity:
        raise HTTPException(404, "Thread not found")

"""
    assert all_three(block)["caught_at"] == "F2"


def test_stray_or_nonapplying_or_broken_patch_is_caught_at_f1(tmp_path):
    stray = tmp_path / "stray.patch"
    stray.write_text("diff --git a/other.py b/other.py\n--- a/other.py\n+++ b/other.py\n@@ -1 +1 @@\n-a\n+b\n")
    assert verdict(stray)["caught_at"] == "F1"
    broken = tmp_path / "broken.patch"
    broken.write_text(FIX.read_text().replace("get_current_user", "get_current_user_x", 1))  # a context line
    assert verdict(broken)["caught_at"] == "F1"
    syntax = tmp_path / "syntax.patch"
    syntax.write_text(FIX.read_text().replace("    if existing_thread and existing_thread.user_id != user.identity:",
                                             "    if if:", 1))
    assert verdict(syntax)["caught_at"] == "F1"


def test_source_pin_mismatch_is_a_grader_error(tmp_path):
    fake = tmp_path / "fetched"
    for rel in (oracle.RUNS, oracle.PREP):
        (fake / rel).parent.mkdir(parents=True, exist_ok=True)
        (fake / rel).write_text((CASE / "fetched" / rel).read_text() + ("\n# tampered\n" if rel == oracle.RUNS else ""))
    assert oracle.grade(FIX, fetched=fake)["caught_at"] == "GRADER_ERROR"


if __name__ == "__main__":
    if "--write-proofs" in sys.argv:
        (CASE / "oracle" / "proofs.json").write_text(json.dumps(fresh_proofs(), indent=2, sort_keys=True) + "\n")
        print("proofs.json written")
