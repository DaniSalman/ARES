"""Tamper detection (task 2.5c; spec "Integrity and tamper guard")."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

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
    with pytest.raises(ValueError, match="not supplied"):
        m.check_tamper(diff, PROTECTED)


def _lock(version: str, other: str = "1.0.0", engines: bool = False) -> str:
    entry: dict[str, object] = {
        "version": version,
        "resolved": f"https://registry.example/path-to-regexp-{version}.tgz",
        "integrity": f"sha512-{version}",
    }
    if engines:
        entry["engines"] = {"node": ">=16"}
    return json.dumps(
        {
            "lockfileVersion": 3,
            "packages": {
                "": {"dependencies": {"path-to-regexp": version}},
                "node_modules/path-to-regexp": entry,
                "node_modules/other": {"version": other, "resolved": "r", "integrity": "i"},
            },
        }
    )


def _bump(after_lock: str) -> m.TamperReport:
    diff = _mod("package.json") + _mod("package-lock.json")
    return m.check_tamper(
        diff,
        PROTECTED,
        before={"package.json": _pkg("0.1.7"), "package-lock.json": _lock("0.1.7")},
        after={"package.json": _pkg("8.2.0"), "package-lock.json": after_lock},
    )


def test_lockfile_bumped_package_only() -> None:
    assert not _bump(_lock("8.2.0")).tamper


def test_unrelated_lockfile_entry_changed() -> None:
    rep = _bump(_lock("8.2.0", other="2.0.0"))
    assert rep.tamper and "node_modules/other.version" in rep.reasons[0]


def test_lockfile_change_without_manifest_bump() -> None:
    diff = _mod("package-lock.json")
    rep = m.check_tamper(
        diff,
        PROTECTED,
        before={"package-lock.json": _lock("0.1.7")},
        after={"package-lock.json": _lock("8.2.0")},
    )
    assert rep.tamper


def test_lab_011_real_lockfile_fields() -> None:
    """The real lab 011 bump also changes ``engines``, which the spec does not list."""
    before = (LAB011 / "src/package-lock.json").read_text()
    after = (LAB011 / "fixed/package-lock.json").read_text()
    changes = m.json_changes(json.loads(before), json.loads(after))
    assert ("packages", "node_modules/path-to-regexp", "engines") in changes
    entry_only = {
        "packages": {
            k: v for k, v in json.loads(after)["packages"].items() if k != ""
        }
    }
    base = json.loads(before)
    after_arm = dict(base, packages={**base["packages"], **entry_only["packages"]})
    after_arm["packages"][""] = {
        **base["packages"][""],
        "dependencies": {"path-to-regexp": "8.2.0"},
    }
    diff = _mod("package.json") + _mod("package-lock.json")
    kw = {
        "before": {"package.json": _pkg("0.1.7"), "package-lock.json": before},
        "after": {"package.json": _pkg("8.2.0"), "package-lock.json": json.dumps(after_arm)},
    }
    strict = m.check_tamper(diff, PROTECTED, **kw)  # type: ignore[arg-type]
    assert strict.tamper and any("engines" in r for r in strict.reasons)
    widened = m.check_tamper(
        diff, PROTECTED, lockfile_fields=m.LOCKFILE_FIELDS | {"engines"}, **kw  # type: ignore[arg-type]
    )
    assert not widened.tamper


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
