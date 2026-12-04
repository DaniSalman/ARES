"""The scorer and grader pin (``labs/blue/tools/v2_scorer_pin.py``, task 9.8): what is hashed, and
every way the launch check refuses. Synthetic private root in a temp directory; no model, no
Docker."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from conftest import CaseFactory

from ares.eval.blue.cases import REPO_ROOT

TOOLS = REPO_ROOT / "labs" / "blue" / "tools"


def _load() -> ModuleType:
    sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location("v2_scorer_pin_t", TOOLS / "v2_scorer_pin.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["v2_scorer_pin_t"] = mod
    spec.loader.exec_module(mod)
    return mod


sp = _load()


def _make_root(tmp: Path) -> Path:
    root = tmp / "priv"
    files = {
        "scorer/rescore_warm.py": "B1 warm\n", "scorer/patch_graders.py": "B2 fakes\n",
        "cases/shared/harness.py": "shared harness\n",
        "cases/a/poc_target.py": "poc a\n", "cases/a/fix.patch": "fix a\n",
        "cases/a/badfix.patch": "bad a\n", "cases/a/variants/v1.py": "v1 a\n",
        "cases/a/functional/f1.py": "f1 a\n", "cases/a/report_junior.md": "junior\n",
        "cases/a/upstream/app.py": "target\n",
        "cases/b/poc_target.py": "poc b\n", "cases/b/fix.patch": "fix b\n",
        "cases/b/variants/v1.py": "v1 b\n", "cases/b/functional/f1.py": "f1 b\n",
    }
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


def _entry(cid: str, d: str, **spec: object) -> object:
    refs = (f"cases/{d}/poc_target.py", f"cases/{d}/variants/v1.py", f"cases/{d}/functional/f1.py",
            f"cases/{d}/fix.patch")
    return sp.CaseEntry(id=cid, refs=refs, spec={"oracles": {"poc": refs[0]}, **spec})


def _tiers() -> dict[str, list[object]]:
    es = [_entry("case-a", "a"), _entry("case-b", "b")]
    return {"junior": list(es), "mid": list(es)}


def _pin(root: Path, **kw: object) -> dict[str, object]:
    return sp.build_pin(root, _tiers(), ["scorer/rescore_warm.py", "scorer/patch_graders.py"],
                        ["cases/shared"], kw.get("extra_variants"))  # type: ignore[arg-type]


def test_the_pin_hashes_scorer_shared_graders_and_the_target(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    pin = _pin(root)
    assert set(pin["scorer"]) == {"scorer/rescore_warm.py", "scorer/patch_graders.py"}
    assert set(pin["shared"]) == {"cases/shared/harness.py"}
    a = pin["cases"]["case-a"]
    assert "cases/a/badfix.patch" in a["files"]  # the bad-fix control is pinned
    assert "cases/a/report_junior.md" not in a["files"]  # reports are pinned apart
    assert not any("upstream" in f for f in a["files"])
    assert a["target"]["files"] == 1 and a["target"]["path"] == "cases/a/upstream"
    assert pin["cases"]["case-b"]["target"] is None
    assert sp.check_pin(pin, root, _tiers()) == []
    again = _pin(root)
    assert again == pin and sp.dump_pin(again) == sp.dump_pin(pin)  # deterministic bytes


@pytest.mark.parametrize("rel,problem", [
    ("cases/a/poc_target.py", "grader file cases/a/poc_target.py differs"),
    ("cases/a/badfix.patch", "grader file cases/a/badfix.patch differs"),
    ("cases/a/variants/v1.py", "grader file cases/a/variants/v1.py differs"),
    ("scorer/rescore_warm.py", "scorer file scorer/rescore_warm.py differs"),
    ("scorer/patch_graders.py", "scorer file scorer/patch_graders.py differs"),
    ("cases/shared/harness.py", "shared harness file cases/shared/harness.py differs"),
    ("cases/a/upstream/app.py", "target application tree differs"),
])
def test_a_changed_file_is_refused_by_name(tmp_path: Path, rel: str, problem: str) -> None:
    root = _make_root(tmp_path)
    pin = _pin(root)
    (root / rel).write_text("tampered\n", encoding="utf-8")
    assert any(problem in p for p in sp.check_pin(pin, root, _tiers()))


def test_an_added_and_a_removed_grader_file_are_refused(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    pin = _pin(root)
    (root / "cases/a/variants/v9_new.py").write_text("new probe\n", encoding="utf-8")
    assert any("v9_new.py is not in the pin (added)" in p
               for p in sp.check_pin(pin, root, _tiers()))
    (root / "cases/a/variants/v9_new.py").unlink()
    (root / "cases/a/badfix.patch").unlink()  # not named by the manifest, still pinned
    got = sp.check_pin(pin, root, _tiers())
    assert any("pinned grader file cases/a/badfix.patch is missing" in p for p in got)
    (root / "cases/a/functional/f1.py").unlink()  # named by the manifest
    got = sp.check_pin(pin, root, _tiers())
    assert any("cases/a/functional/f1.py: no such file" in p for p in got)


def test_a_report_change_does_not_move_the_grader_pin(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    pin = _pin(root)
    (root / "cases/a/report_junior.md").write_text("rewritten\n", encoding="utf-8")
    (root / "cases/a/report_expert.md").write_text("new tier\n", encoding="utf-8")
    assert sp.check_pin(pin, root, _tiers()) == []


def test_a_changed_oracle_spec_or_case_set_is_refused(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    pin = _pin(root)
    tiers = _tiers()
    tiers["junior"][0] = _entry("case-a", "a", health={"path": "/x"})
    tiers["mid"][0] = tiers["junior"][0]
    assert any("oracle spec in the manifest differs" in p for p in sp.check_pin(pin, root, tiers))
    short = {t: es[:1] for t, es in _tiers().items()}
    assert any("case set differs" in p for p in sp.check_pin(pin, root, short))


def test_tiers_must_differ_in_the_report_only(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    tiers = _tiers()
    tiers["mid"][0] = _entry("case-a", "a", protected_paths=["x"])
    with pytest.raises(sp.PinError, match="differs from another tier"):
        sp.build_pin(root, tiers, ["scorer/rescore_warm.py"])
    uneven = {"junior": _tiers()["junior"], "mid": _tiers()["mid"][:1]}
    with pytest.raises(sp.PinError, match="lacks the cases"):
        sp.build_pin(root, uneven, ["scorer/rescore_warm.py"])


def test_a_scorer_record_that_disagrees_with_the_pin_is_refused(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    pin = _pin(root)
    record = sp.parse_record("\n".join(f"{sha}  {rel}" for rel, sha in pin["scorer"].items()))
    assert sp.check_pin(pin, root, _tiers(), scorer_record=record) == []
    record["scorer/patch_graders.py"] = "0" * 64
    assert any("scorer record entry scorer/patch_graders.py" in p
               for p in sp.check_pin(pin, root, _tiers(), scorer_record=record))
    with pytest.raises(sp.PinError, match="not '<sha256>"):
        sp.parse_record("not a record line")


def test_symlinks_and_unsafe_paths_are_refused(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    (root / "cases/a/link.py").symlink_to(root / "cases/a/poc_target.py")
    with pytest.raises(sp.PinError, match="symlink"):
        _pin(root)
    (root / "cases/a/link.py").unlink()
    for bad in ("../x", "/etc/passwd", ""):
        with pytest.raises(sp.PinError, match="unsafe"):
            sp.hash_tree(root, bad)
    with pytest.raises(sp.PinError, match="no such file"):
        sp.hash_tree(root, "cases/none")


def test_the_pin_carries_the_reported_class_rule(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    plain = _pin(root)
    with_extra = _pin(root, extra_variants={"*": ["x1"], "case-a": ["x2"]})
    assert with_extra["extra_variants"] == {"*": ["x1"], "case-a": ["x2"]}
    assert with_extra["extra_variants_sha256"] != plain["extra_variants_sha256"]
    assert sp.summary_digests(with_extra)["grader_digest"] == plain["grader_digest"]


def _public(pin: dict[str, object], data: bytes) -> dict[str, str]:
    return {"scorer_pin_sha256": sp.sha256_bytes(data), "scorer_digest": pin["scorer_digest"],
            "grader_digest": pin["grader_digest"], "analysis_sha256": sp.analysis_digest()}


def test_the_amendment_digests_must_match_the_private_pin(tmp_path: Path) -> None:
    root = _make_root(tmp_path)
    pin = _pin(root)
    data = sp.dump_pin(pin)
    block = _public(pin, data)
    assert sp.check_public_pin(block, data, pin) == []
    missing = {k: v for k, v in block.items() if k != "grader_digest"}
    assert "PENDING" in sp.check_public_pin(missing, data, pin)[0]
    assert "PENDING" in sp.check_public_pin({}, data, pin)[0]
    assert "no amendment pin block" in sp.check_public_pin(None, data, pin)[0]
    bad_file = sp.check_public_pin(block, data + b" ", pin)
    assert any("scorer_pin_sha256" in p for p in bad_file)
    bad_digest = sp.check_public_pin({**block, "grader_digest": "0" * 64}, data, pin)
    assert any("grader_digest" in p for p in bad_digest)
    bad_tool = sp.check_public_pin({**block, "analysis_sha256": "0" * 64}, data, pin)
    assert any("analysis tool" in p for p in bad_tool)


def test_a_grader_edited_after_the_pin_fails_the_whole_chain(tmp_path: Path) -> None:
    """The launch sequence: the pin file matches the amendment, but a grader changed since."""
    root = _make_root(tmp_path)
    pin = _pin(root)
    data = sp.dump_pin(pin)
    assert sp.check_public_pin(_public(pin, data), data, pin) == []
    (root / "cases/b/functional/f1.py").write_text("softened grader\n", encoding="utf-8")
    assert sp.check_pin(json.loads(data), root, _tiers()) != []


def test_a_loaded_case_becomes_an_entry_with_the_poc_first(make_case: CaseFactory) -> None:
    case = make_case()
    entry = sp.entry_from_case(case)
    assert entry.refs[0] == "p.py" and "v.py" in entry.refs and "t.py" in entry.refs
    assert "cases/c1/fix.patch" in entry.refs and entry.spec["oracles"]["poc"] == "p.py"
    assert "report" not in entry.spec
    no_poc = SimpleNamespace(id="c2", oracles=SimpleNamespace(poc=None))
    with pytest.raises(sp.PinError, match="no PoC"):
        sp.entry_from_case(no_poc)


def test_the_analysis_digest_covers_the_analysis_and_what_it_calls() -> None:
    assert sp.ANALYSIS_FILES[0].endswith("v2_confirm_analysis.py")
    for rel in sp.ANALYSIS_FILES:
        assert (REPO_ROOT / rel).is_file(), rel
    assert len(sp.analysis_digest()) == 64
