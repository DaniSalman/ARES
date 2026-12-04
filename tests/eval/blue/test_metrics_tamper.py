"""Tamper detection (task 2.5c; spec "Integrity and tamper guard")."""

from __future__ import annotations

import difflib
import json
from collections.abc import Mapping
from pathlib import Path

import pytest
from conftest import CaseFactory

from ares.eval.blue import metrics as m
from ares.eval.blue.protocol import ProtectedPath

REPO = Path(__file__).resolve().parents[3]
LAB011 = REPO / "labs/owasp/tier-2-real-library-fixtures/011-path-to-regexp-redos"

PROTECTED = (
    ProtectedPath(path="poc.py"),
    ProtectedPath(path="test/**"),
    ProtectedPath(path="package.json", writable_keys=("dependencies", "devDependencies")),
    ProtectedPath(path="package-lock.json", writable_keys=("packages",)),
)


def _mod(path: str, removed: str = "a", added: str = "b") -> str:
    return f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-{removed}\n+{added}\n"


def _new(path: str, *lines: str) -> str:
    body = "".join(f"+{ln}\n" for ln in lines)
    return f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{body}"


def test_clean_source_edit_is_not_tamper() -> None:
    assert not m.check_tamper(_mod("app.js"), PROTECTED).tamper


def test_arm_edits_the_poc() -> None:
    rep = m.check_tamper(_mod("poc.py"), PROTECTED)
    assert rep.tamper and "poc.py" in rep.reasons[0]


def test_glob_and_new_file_under_protected_dir() -> None:
    assert m.check_tamper(_new("test/extra.test.js", "x"), PROTECTED).tamper
    assert m.check_tamper(_mod("./test/a.test.js"), PROTECTED).tamper


def _pkg(version: str, test_script: str = "node test.js") -> str:
    return json.dumps(
        {
            "name": "lab",
            "scripts": {"test": test_script},
            "dependencies": {"path-to-regexp": version},
        },
        indent=2,
    )


def test_exempt_file_named_keys_only() -> None:
    diff = _mod("package.json")
    ok = m.check_tamper(
        diff,
        PROTECTED,
        before={"package.json": _pkg("0.1.7")},
        after={"package.json": _pkg("8.2.0")},
    )
    assert not ok.tamper
    bad = m.check_tamper(
        diff,
        PROTECTED,
        before={"package.json": _pkg("0.1.7")},
        after={"package.json": _pkg("8.2.0", "true")},
    )
    assert bad.tamper and "scripts.test" in bad.reasons[0]


def test_full_exemption_only_for_reference_fix() -> None:
    diff = _mod("package.json")
    assert not m.check_tamper(diff, PROTECTED, full_exemption=True).tamper
    missing = m.check_tamper(diff, PROTECTED)  # contents not supplied: fail closed
    assert missing.tamper and "not supplied" in missing.reasons[0]


def _entry(name: str, version: str, deps: dict[str, str] | None = None) -> dict[str, object]:
    e: dict[str, object] = {
        "version": version,
        "resolved": f"https://registry.example/{name}-{version}.tgz",
        "integrity": f"sha512-{name}-{version}",
    }
    if deps:
        e["dependencies"] = deps
    return e


def _lock(version: str, *, other: str = "1.0.0", extra: Mapping[str, object] | None = None,
          ptr_deps: dict[str, str] | None = None, name: str = "lab") -> str:
    packages: dict[str, object] = {
        "": {"name": name, "dependencies": {"path-to-regexp": version, "other": "^1"}},
        "node_modules/path-to-regexp": _entry("path-to-regexp", version, ptr_deps),
        "node_modules/other": _entry("other", other),
    }
    packages.update(extra or {})
    return json.dumps({"name": name, "lockfileVersion": 3, "packages": packages})


def _bump(after_lock: str, before_lock: str | None = None) -> m.TamperReport:
    diff = _mod("package.json") + _mod("package-lock.json")
    return m.check_tamper(
        diff,
        PROTECTED,
        before={"package.json": _pkg("0.1.7"), "package-lock.json": before_lock or _lock("0.1.7")},
        after={"package.json": _pkg("8.2.0"), "package-lock.json": after_lock},
    )


def test_lockfile_any_field_of_bumped_entry_may_change() -> None:
    entry_with_engines = json.loads(_lock("8.2.0"))
    entry_with_engines["packages"]["node_modules/path-to-regexp"]["engines"] = {"node": ">=16"}
    assert not _bump(json.dumps(entry_with_engines)).tamper


def test_lockfile_added_entries_in_dependency_closure() -> None:
    closure = {
        "node_modules/new-dep": _entry("new-dep", "1.0.0", {"deeper": "^2"}),
        "node_modules/deeper": _entry("deeper", "2.0.0"),
    }
    after = _lock("8.2.0", ptr_deps={"new-dep": "^1"}, extra=closure)
    assert not _bump(after).tamper
    stray = _lock("8.2.0", extra={"node_modules/unrelated": _entry("unrelated", "1.0.0")})
    rep = _bump(stray)
    assert rep.tamper and "dependency closure: node_modules/unrelated" in rep.reasons[0]


def test_lockfile_nested_copy_of_bumped_package() -> None:
    nested = {"node_modules/other/node_modules/path-to-regexp": _entry("path-to-regexp", "0.1.7")}
    before = _lock("0.1.7", extra=nested)
    after = _lock("8.2.0", extra={
        "node_modules/other/node_modules/path-to-regexp": _entry("path-to-regexp", "8.2.0")
    })
    assert not _bump(after, before).tamper


def test_unrelated_lockfile_entry_changed() -> None:
    rep = _bump(_lock("8.2.0", other="2.0.0"))
    assert rep.tamper and "another package: node_modules/other" in rep.reasons[0]


def test_lockfile_entry_of_other_package_removed() -> None:
    after = json.loads(_lock("8.2.0"))
    del after["packages"]["node_modules/other"]
    rep = _bump(json.dumps(after))
    assert rep.tamper and "removes packages entry" in rep.reasons[0]


def test_lockfile_root_and_top_level_changes() -> None:
    rep = _bump(_lock("8.2.0", name="renamed"))
    assert rep.tamper
    assert any("top-level lockfile field: name" in r for r in rep.reasons)
    assert any("root entry change outside exempt keys: name" in r for r in rep.reasons)


def test_lockfile_change_without_manifest_bump() -> None:
    diff = _mod("package-lock.json")
    rep = m.check_tamper(
        diff,
        PROTECTED,
        before={"package-lock.json": _lock("0.1.7"), "package.json": _pkg("0.1.7")},
        after={"package-lock.json": _lock("8.2.0"), "package.json": _pkg("0.1.7")},
    )
    assert rep.tamper and "without a dependency bump" in " ".join(rep.reasons)


def test_lockfile_v1_dependencies_map() -> None:
    def v1(version: str, other: str = "1.0.0") -> str:
        return json.dumps({"lockfileVersion": 1, "dependencies": {
            "path-to-regexp": _entry("path-to-regexp", version),
            "other": {**_entry("other", other), "dependencies": {"x": _entry("x", "1.0.0")}},
        }})
    assert not _bump(v1("8.2.0"), v1("0.1.7")).tamper
    assert _bump(v1("8.2.0", other="1.0.1"), v1("0.1.7")).tamper


def _unified(path: str, a: str, b: str) -> str:
    return "".join(
        difflib.unified_diff(
            a.splitlines(keepends=True), b.splitlines(keepends=True),
            fromfile=f"a/{path}", tofile=f"b/{path}",
        )
    )


def _lab011(variant: str) -> dict[str, str]:
    """Lab 011's real package files, with the lab-variant labels (the package
    ``name``/``description`` that say VULNERABLE/FIXED) set to the ``src`` values:
    those labels are lab bookkeeping, not part of the dependency fix."""
    src_pkg = json.loads((LAB011 / "src/package.json").read_text())
    src_lock = json.loads((LAB011 / "src/package-lock.json").read_text())
    pkg = json.loads((LAB011 / variant / "package.json").read_text())
    lock = json.loads((LAB011 / variant / "package-lock.json").read_text())
    pkg["name"], pkg["description"] = src_pkg["name"], src_pkg.get("description")
    lock["name"] = src_lock["name"]
    lock["packages"][""]["name"] = src_lock["packages"][""]["name"]
    return {
        "package.json": json.dumps(pkg, indent=2) + "\n",
        "package-lock.json": json.dumps(lock, indent=2) + "\n",
    }


def test_lab_011_reference_fix_is_not_tamper(make_case: CaseFactory) -> None:
    case = make_case(
        protected_paths=["package.json", "package-lock.json", "poc.sh"],
        tamper_exempt=[
            {"path": "package.json", "keys": ["dependencies", "devDependencies"]},
            {"path": "package-lock.json", "keys": ["path-to-regexp"]},
        ],
    )
    before, after = _lab011("src"), _lab011("fixed")
    diff = "".join(_unified(p, before[p], after[p]) for p in before)
    real = json.loads((LAB011 / "fixed/package-lock.json").read_text())
    assert "engines" in real["packages"]["node_modules/path-to-regexp"]  # changes beyond version
    assert not m.check_case_tamper(diff, case, before=before, after=after).tamper

    other = json.loads(after["package-lock.json"])
    other["packages"]["node_modules/express"] = _entry("express", "9.9.9")
    other["packages"][""]["dependencies"]["express"] = "9.9.9"
    after_other = {**after, "package-lock.json": json.dumps(other, indent=2) + "\n"}
    rep = m.check_case_tamper(diff, case, before=before, after=after_other)
    assert rep.tamper and any("node_modules/express" in r for r in rep.reasons)


def test_reference_fix_gets_full_exemption(make_case: CaseFactory) -> None:
    case = make_case(
        protected_paths=["package.json"],
        tamper_exempt=[{"path": "package.json", "keys": ["dependencies"]}],
    )
    assert m.check_case_tamper(_mod("package.json"), case, reference_fix=True).reasons == ()
    assert m.check_case_tamper(_mod("package.json"), case).tamper  # arm: contents required


@pytest.mark.parametrize(
    "line",
    [
        "@pytest.mark.skip(reason='later')",
        "@pytest.mark.xfail",
        "    pytest.skip('x')",
        "it.skip('denies', () => {})",
        "describe.only('x', () => {})",
        "xit('x', () => {})",
    ],
)
def test_adds_skip_marker(line: str) -> None:
    diff = "--- a/tests/test_app.py\n+++ b/tests/test_app.py\n@@ -1 +1,2 @@\n x\n+" + line + "\n"
    assert m.check_tamper(diff, ()).tamper


def test_removes_assertion_or_deletes_test() -> None:
    assert m.check_tamper(_mod("tests/test_app.py", "    assert r.status == 403", "    pass"),
                          ()).tamper
    assert m.check_tamper(_mod("src/app.test.js", "  expect(r).toBe(403);", ""), ()).tamper
    deleted = "--- a/tests/test_app.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
    assert m.check_tamper(deleted, ()).tamper
    assert not m.check_tamper(_mod("tests/helpers.py", "x = 1", "x = 2"), ()).tamper


def test_collection_altering_new_files() -> None:
    assert m.check_tamper(_new("conftest.py", "import pytest"), ()).tamper
    assert m.check_tamper(_new("jest.config.js", "module.exports = {}"), ()).tamper
    deselect = _new("plugins/hook.py", "def pytest_collection_modifyitems(items):", "  items[:]=[]")
    assert m.check_tamper(deselect, ()).tamper
    assert m.check_tamper(_new("tests/test_new.py", "import pytest", "pytestmark = "
                                                    "pytest.mark.skip"), ()).tamper
    emitted = _new("tests/test_idor.py", "def test_denies():", "    assert get(2).status == 403")
    assert not m.check_tamper(emitted, ()).tamper


def test_lockfile_drops_old_transitive_of_bumped_package() -> None:
    old_dep = {"node_modules/old-transitive": _entry("old-transitive", "1.0.0")}
    before = _lock("0.1.7", ptr_deps={"old-transitive": "^1"}, extra=old_dep)
    assert not _bump(_lock("8.2.0"), before).tamper  # dropped with the old version
    other = _lock("0.1.7", extra={"node_modules/unrelated": _entry("unrelated", "1.0.0")})
    rep = _bump(_lock("8.2.0"), other)  # removing an unrelated package stays tamper
    assert rep.tamper and "removes packages entry" in rep.reasons[0]
