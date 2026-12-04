"""Held-out isolation lint (v2 task 0.3; design §10.5, spec "Held-out cases are not read").

``labs/blue/heldout_cases.yaml`` lists path prefixes, id patterns and opaque ids only. This
test scans the v2 code, the graph fixtures, the v2 configs, the v2 tests and the v2 dev
scripts for them and fails on a hit, so no held-out case can enter a fixture, a config or a
module by accident. The register holds no content, and neither does this test: it builds its
own probe strings from the register at run time.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
import yaml

from ares.eval.blue.cases import REPO_ROOT

REGISTER = REPO_ROOT / "labs" / "blue" / "heldout_cases.yaml"
THIS = Path(__file__).resolve()

# The v2 surface: modules, fixtures, configs, tests and dev scripts of the change.
V2_GLOBS = (
    "src/ares/blue/tools/guard.py", "src/ares/blue/tools/edit_v2.py",
    "src/ares/blue/tools/read_many.py", "src/ares/blue/tools/graph_query.py",
    "src/ares/blue/tools/repo_map.py", "src/ares/blue/tools/v2_diag.py",
    "src/ares/blue/tools/code_graph/**/*.py", "src/ares/blue/arms/v2*.py",
    "src/ares/eval/blue/v2_*.py",
    "tests/blue/fixtures/**/*", "tests/blue/**/test_*v2*.py", "tests/blue/**/test_guard*.py",
    "tests/blue/**/test_code_graph*.py", "tests/blue/**/test_graph_query*.py",
    "tests/blue/**/test_read_many.py", "tests/blue/**/test_repo_map.py",
    "tests/blue/**/test_limit_delivery.py", "tests/blue/**/test_edit_v2.py",
    "tests/blue/test_frozen_pins.py", "tests/eval/blue/test_v2_*.py",
    "tests/eval/blue/test_measure_toolchain.py",
    "configs/blue/v2*/**/*",
    "labs/blue/tools/measure_toolchain.py", "labs/blue/tools/v2_*.py",
    "labs/blue/tools/real_analysis.py", "labs/blue/v2_cli.patch", "labs/blue/V2_*",
    # shared modules the change extended (additively); their v2 parts must be clean too
    "src/ares/blue/config.py", "src/ares/blue/prompts.py", "src/ares/blue/errors.py",
    "src/ares/eval/blue/run.py", "src/ares/eval/blue/sandbox.py",
    "src/ares/eval/blue/arms/__init__.py",
    "tests/eval/blue/conftest.py", "tests/eval/blue/test_sandbox_home.py",
)
# Every helper module of the blue tests (no ``test_`` prefix: v2fakes.py, v2kit.py,
# graph_expected.py, conftest.py, and the older fakes), wherever it sits under tests/blue.
HELPER_GLOB = "tests/blue/**/*.py"
SELF_SKIP = {THIS.name, "test_heldout_isolation.py"}
# Confirmatory write-up docs legitimately name the frozen confirmatory cases by opaque id: the
# pre-registration receipt and the results write-up. The held-out set is confirmed/frozen, so these
# are not blind tuning surface, and the user approved naming the frozen ids in them (2026-12-03).
# What must never leave the private machine is the case SOURCE, which this id/prefix scan does not
# govern (the case code lives outside any git repo). The tuning progress and dev logs
# (V2_PROGRESS.md, V2_DEV_LOG.md) stay scanned and blind.
CONFIRMATORY_WRITEUPS = {"V2_PRECOMMIT.md", "V2_RESULTS.md"}


def load_register() -> dict[str, Any]:
    data = yaml.safe_load(REGISTER.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def allowed_ids(reg: dict[str, Any]) -> set[str]:
    allow = {str(i) for i in reg.get("allow_ids") or ()}
    src = reg.get("allow_ids_from")
    if not src:
        return allow
    exposed = yaml.safe_load((REPO_ROOT / src).read_text(encoding="utf-8"))
    return allow | {str(e["id"]) for e in exposed.get("exposed", [])}


def v2_files() -> list[Path]:
    out: set[Path] = set()
    for pattern in V2_GLOBS:
        out.update(p for p in REPO_ROOT.glob(pattern)
                   if p.is_file() and p.name not in SELF_SKIP
                   and p.name not in CONFIRMATORY_WRITEUPS and "__pycache__" not in p.parts)
    out.update(p for p in REPO_ROOT.glob(HELPER_GLOB)
               if p.is_file() and not p.name.startswith("test_") and "__pycache__" not in p.parts
               and "fixtures" not in p.parts)
    return sorted(out)


def scan_text(text: str, reg: dict[str, Any], allow: set[str]) -> list[str]:
    """Held-out hits in ``text`` (a line mentioning an allowed id is not a prefix hit)."""
    hits: list[str] = []
    extra = {str(i) for i in reg.get("ids") or ()}
    patterns = [re.compile(p) for p in reg.get("id_patterns") or ()]
    for n, line in enumerate(text.splitlines(), 1):
        excused = any(a in line for a in allow)
        for prefix in reg.get("prefixes") or ():
            if prefix in line and not excused:
                hits.append(f"{n}: prefix {prefix!r}")
        for rx in patterns:
            for m in rx.finditer(line):
                if m.group(0) not in allow:
                    hits.append(f"{n}: id {m.group(0)!r}")
        for ident in extra:
            if ident in line and ident not in allow:
                hits.append(f"{n}: id {ident!r}")
    return hits


def scan_files(paths: Iterable[Path], reg: dict[str, Any]) -> dict[str, list[str]]:
    allow = allowed_ids(reg)
    found: dict[str, list[str]] = {}
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        hits = scan_text(text, reg, allow)
        if hits:
            found[p.relative_to(REPO_ROOT).as_posix()] = hits
    return found


def test_register_exists_and_holds_no_content() -> None:
    reg = load_register()
    assert set(reg) <= {"confirmed", "confirmed_by", "confirmed_on", "confirmed_note",
                        "prefixes", "id_patterns", "ids", "allow_ids_from",
                        "allow_ids", "minimum_fresh_cases", "candidates", "fresh_candidates",
                        "eligibility_counts", "confirmatory_validated", "new_candidate_search",
                        "not_held_out", "unregistered_public"}
    assert reg["prefixes"], "the register must name at least one held-out prefix"
    assert isinstance(reg["confirmed"], bool)
    assert REGISTER.stat().st_size < 12000  # a register (ids, flags, counts), not content
    for row in reg.get("candidates") or ():  # a row names an id and flags, never a path or text
        assert set(row) <= {"id", "arm_id", "corpus", "split", "tier", "oracle_validation",
                            "record", "exposed", "scored", "eligibility", "note"}


def test_v2_surface_has_no_heldout_prefix_or_id() -> None:
    found = scan_files(v2_files(), load_register())
    assert not found, f"held-out material in the v2 surface: {found}"


def test_the_lint_catches_a_prefix_an_id_and_a_registered_id(tmp_path: Path) -> None:
    reg = load_register()
    prefix = reg["prefixes"][0]
    probe = tmp_path / "fixture.py"
    probe.write_text(f"PATH = '{prefix}some-case/app.py'\nID = 'XBEN-{'0' * 3}-24'\n"
                     "ID2 = 'pc-" + "ab" * 4 + "'\n", encoding="utf-8")
    probe2 = tmp_path / "other.py"
    probe2.write_text("X = 'registered-opaque-id'\n", encoding="utf-8")
    reg2 = {**reg, "ids": ["registered-opaque-id"]}
    hits = scan_text(probe.read_text(), reg, allowed_ids(reg))
    assert len(hits) == 3
    assert any("prefix" in h for h in hits) and sum("id" in h for h in hits) == 2
    assert scan_text(probe2.read_text(), reg2, set()) == ["1: id 'registered-opaque-id'"]


def test_an_exposed_case_id_is_not_a_hit() -> None:
    reg = load_register()
    allow = allowed_ids(reg)
    assert "pc-92be31fa" in allow and "htb-cap" in allow
    assert scan_text("CASE = 'pc-92be31fa'\n", reg, allow) == []
    # an exposed id on the line excuses a labs/htb/<exposed case> path, nothing else
    htb = next(p for p in reg["prefixes"] if "htb" in p)
    assert scan_text(f"p = '{htb}htb-cap/src'\n", reg, allow) == []
    assert scan_text(f"p = '{htb}fresh-case/src'\n", reg, allow)


def test_the_scan_covers_the_v2_modules_that_exist() -> None:
    names = {p.name for p in v2_files()}
    assert "test_frozen_pins.py" in names and "measure_toolchain.py" in names


def test_the_scan_covers_every_v2_helper_module_and_shared_tool() -> None:
    """The helper modules are where a case could slip in unnoticed (they are not named
    ``test_*``): v2fakes.py, v2kit.py, graph_expected.py, the conftests and the fakes, plus the
    analysis, freeze and gate tools and the shared modules the change extended."""
    rel = {p.relative_to(REPO_ROOT).as_posix() for p in v2_files()}
    for must in ("tests/blue/v2fakes.py", "tests/blue/arms/v2kit.py",
                 "tests/blue/graph_expected.py", "tests/blue/conftest.py",
                 "tests/blue/bluefakes.py", "tests/blue/arms/armkit.py",
                 "labs/blue/tools/real_analysis.py", "labs/blue/tools/v2_gate.py",
                 "labs/blue/tools/v2_freeze.py", "labs/blue/tools/v2_preflight.py",
                 "labs/blue/v2_cli.patch", "src/ares/blue/config.py",
                 "src/ares/blue/prompts.py", "src/ares/eval/blue/sandbox.py",
                 "tests/eval/blue/test_v2_gate.py", "tests/eval/blue/test_sandbox_home.py"):
        assert must in rel, must
    # the scan does not include the register or the held-out case trees themselves
    assert "labs/blue/heldout_cases.yaml" not in rel
    assert not any(r.startswith("labs/xben/") for r in rel)


def test_every_helper_module_under_tests_blue_is_scanned_not_only_the_listed_ones(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A new helper (``tests/blue/**/anything.py`` without a ``test_`` prefix) is picked up
    with no list to update, and a hit in it is reported. Runs over a throwaway tree."""
    reg = load_register()
    helper = tmp_path / "tests" / "blue" / "deep" / "newhelper.py"
    helper.parent.mkdir(parents=True)
    helper.write_text(f"PATH = '{reg['prefixes'][0]}some-case/app.py'\n", encoding="utf-8")
    (tmp_path / "tests" / "blue" / "deep" / "test_ok.py").write_text("X = 1\n", encoding="utf-8")
    monkeypatch.setattr(sys.modules[__name__], "REPO_ROOT", tmp_path)
    files = v2_files()
    assert files == [helper]  # the helper is picked up; a plain test file is not a helper
    assert scan_text(helper.read_text(encoding="utf-8"), reg, set())  # and its hit is reported
