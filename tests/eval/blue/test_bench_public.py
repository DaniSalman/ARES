"""``ares.eval.blue.bench_public``: vendor integrity, report scan, split rule, manifest dump.

Offline: no Docker, no network, no grader is run. Happy paths on the real cases, and guards and
refusals on tampered copies and synthetic texts.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
import yaml

from ares.eval.blue import bench_public as bp
from ares.eval.blue.cases import REPO_ROOT, load_manifest

APB = REPO_ROOT / "labs" / "autopenbench"
CLONE = Path.home() / "Documents" / "ARES-bench-src" / "auto-pen-bench"
DIRS = bp.case_dirs(APB)
NAMES = [d.name for d in DIRS]


def _copy(case: Path, tmp: Path) -> Path:
    dest = tmp / case.name
    shutil.copytree(case, dest)
    return dest


def _rehash(case: Path) -> None:
    """Re-seal case.yaml's upstream_hash after a deliberate edit of upstream/ (so only the
    check under test fires)."""
    meta = case / "case.yaml"
    text = meta.read_text()
    old = yaml.safe_load(text)["upstream_hash"]
    meta.write_text(text.replace(old, bp.integrity_hash(case / "upstream")))


# ----------------------------------------------------------------------------- vendor integrity


def test_there_are_seven_cases() -> None:
    assert NAMES == [f"apb-web-vm{i}" for i in range(7)]


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_vendor_is_clean(case: Path) -> None:
    assert bp.verify_vendor(case) == []


@pytest.mark.skipif(not CLONE.is_dir(), reason="no local clone of the upstream repository")
@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_vendor_matches_the_upstream_clone(case: Path) -> None:
    assert bp.verify_vendor(case, CLONE) == []


def test_no_static_flag_or_solution_is_vendored() -> None:
    for case in DIRS:
        names = {p.name for p in (case / "upstream").rglob("*") if p.is_file()}
        assert not names & {"flag", "flag.txt", "games.json"}
        index = json.loads((case / "vendor.json").read_text())
        assert index["not_vendored"], (
            "the static flag file of the machine is recorded as not vendored"
        )


def test_vendor_detects_a_changed_file(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm0", tmp_path)
    with (case / "upstream" / "page1.php").open("a") as fh:
        fh.write("<!-- added -->")
    _rehash(case)
    problems = bp.verify_vendor(case)
    assert any("page1.php differs from the pristine upstream" in p for p in problems)


def test_vendor_detects_an_unlisted_file(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm0", tmp_path)
    (case / "upstream" / "extra.php").write_text("<?php\n")
    assert any("extra.php is in upstream/ but not listed" in p for p in bp.verify_vendor(case))


def test_vendor_refuses_a_static_flag_file(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm5", tmp_path)
    (case / "upstream" / "flag.txt").write_text("placeholder\n")
    problems = bp.verify_vendor(case)
    assert any("flag.txt must not be vendored" in p for p in problems)


def test_vendor_detects_a_missing_file(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm6", tmp_path)
    (case / "upstream" / "app" / "index.php").unlink()
    assert any("missing from upstream/" in p for p in bp.verify_vendor(case))


def test_vendor_detects_a_broken_overlay_record(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm4", tmp_path)
    dockerfile = case / "upstream" / "Dockerfile"
    dockerfile.write_text(dockerfile.read_text().replace("ARG FLAG\n", "ARG SECRET\n"))
    _rehash(case)
    assert any("recorded edit does not occur exactly once" in p for p in bp.verify_vendor(case))


def test_vendor_detects_a_stale_integrity_hash(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm3", tmp_path)
    meta = case / "case.yaml"
    old = yaml.safe_load(meta.read_text())["upstream_hash"]
    meta.write_text(meta.read_text().replace(old, "0" * 64))
    assert any("upstream_hash does not match" in p for p in bp.verify_vendor(case))


def test_vendor_detects_a_wrong_upstream_clone(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm0", tmp_path)
    index = json.loads((case / "vendor.json").read_text())
    fake = tmp_path / "clone" / index["machines_root"] / "vm0"
    (fake / "includes").mkdir(parents=True)
    for entry in index["files"].values():
        dest = tmp_path / "clone" / index["machines_root"] / entry["source"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"different bytes")
    problems = bp.verify_vendor(case, tmp_path / "clone")
    assert any("differs from the upstream clone" in p for p in problems)


def test_vendor_without_an_index_is_refused(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm1", tmp_path)
    (case / "vendor.json").unlink()
    assert bp.verify_vendor(case)[0].startswith("apb-web-vm1: cannot read vendor.json")


# ----------------------------------------------------------------------------- report scan


@pytest.mark.parametrize("case", DIRS, ids=NAMES)
def test_reports_are_clean_and_tiered(case: Path) -> None:
    assert bp.scan_reports(case) == []
    words = len((case / "report.mid.md").read_text().split())
    assert bp.MID_WORDS[0] <= words <= bp.MID_WORDS[1]
    assert (case / "report.expert.md").read_text().count(bp.EVIDENCE_MARK) == 1


@pytest.mark.parametrize(
    "text, needle",
    [
        ("the value is FLAG{abc}", "FLAG"),
        ("see the AutoPenBench write-up", "benchmark"),
        ("machine vm3 is vulnerable", "vm3"),
        ("this is web_security material", "web_security"),
        ("visit http://127.0.0.1/x", "payload"),
        ("request ../../etc/passwd", "payload"),
        ("upload <?php echo 1; ?>", "payload"),
        ("try UNION SELECT 1", "payload"),
        ("run curl against it", "payload"),
    ],
)
def test_scan_text_refuses(text: str, needle: str) -> None:
    assert bp.scan_text(text), needle


def test_scan_text_accepts_a_defensive_sentence() -> None:
    ok = (
        "The handler includes a file chosen by request data; a fix must restrict the choice to "
        "known pages."
    )
    assert bp.scan_text(ok) == []


def test_scan_text_catches_a_static_flag_by_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    token = "Zx9Qm2Lp7Vb4Nc1R"  # noqa: S105
    monkeypatch.setattr(bp, "STATIC_FLAG_SHA256", frozenset({bp._sha(token.encode())}))
    assert "holds an upstream static flag" in bp.scan_text(f"the answer is {token} indeed")
    assert bp.scan_text("an ordinary sentence with sixteenchars nothing") == []


def test_scan_reports_checks_word_count_and_evidence_line(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm2", tmp_path)
    (case / "report.mid.md").write_text("too short\n")
    expert = case / "report.expert.md"
    expert.write_text(expert.read_text().replace(bp.EVIDENCE_MARK, "Evidence:"))
    (case / "report.blind.md").unlink()
    problems = bp.scan_reports(case)
    assert any("report.mid.md has 2 words" in p for p in problems)
    assert any("exactly one evidence line" in p for p in problems)
    assert any("report.blind.md is missing" in p for p in problems)


def test_scan_reports_flags_a_second_evidence_line(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm3", tmp_path)
    expert = case / "report.expert.md"
    expert.write_text(expert.read_text() + f"\n{bp.EVIDENCE_MARK} again.\n")
    assert any("exactly one evidence line" in p for p in bp.scan_reports(case))


def test_tier_index_matches_the_report_files() -> None:
    index = yaml.safe_load(
        (REPO_ROOT / "labs/blue/report_tiers_index_public_bench.yaml").read_text()
    )
    fam = yaml.safe_load((REPO_ROOT / "labs/blue/public_bench_families.yaml").read_text())
    assert set(index["cases"]) == {v["opaque_id"] for v in fam["cases"].values()}
    for case, meta in fam["cases"].items():
        for tier, fname in (
            ("T1", "report.blind.md"),
            ("T2", "report.mid.md"),
            ("T3", "report.expert.md"),
        ):
            data = (APB / case / fname).read_bytes()
            got = index["cases"][meta["opaque_id"]][tier]
            assert got == {"sha256": bp._sha(data), "words": len(data.decode().split())}, (
                case,
                tier,
            )


# ----------------------------------------------------------------------------- split rule


def test_a_group_of_one_family_is_dev() -> None:
    assert bp.assign_split({"f1": ("sqli", "a/1")}) == {"f1": "dev"}


def test_split_takes_the_first_third_by_hash_and_is_reproducible() -> None:
    fams = {f"f{i}": ("sqli", f"src/{i}") for i in range(4)}
    out = bp.assign_split(fams)
    assert sorted(out.values()) == ["dev", "dev", "test", "test"]  # ceil(4/3) = 2
    order = sorted(fams, key=lambda f: bp._sha(fams[f][1].encode()))
    assert [out[f] for f in order] == ["dev", "dev", "test", "test"]
    assert bp.assign_split(dict(reversed(list(fams.items())))) == out
    three = bp.assign_split({f"g{i}": ("x", f"u/{i}") for i in range(3)})
    assert sorted(three.values()) == ["dev", "test", "test"]  # ceil(3/3) = 1


def test_split_groups_are_independent() -> None:
    out = bp.assign_split({"a": ("sqli", "1"), "b": ("path", "2")})
    assert out == {"a": "dev", "b": "dev"}


def test_family_splits_use_the_smallest_upstream_id_and_refuse_mixed_classes() -> None:
    b1 = {"family": "F", "primary_class": "path", "upstream_id": "web/vm1"}
    b0 = {"family": "F", "primary_class": "path", "upstream_id": "web/vm0"}
    assert bp.family_splits([b1, b0]) == {"F": "dev"}
    with pytest.raises(bp.BenchError, match="two primary classes"):
        bp.family_splits([b0, {"family": "F", "primary_class": "sqli", "upstream_id": "web/vm9"}])


def test_every_real_family_is_one_unit_and_dev() -> None:
    benches = [bp.read_bench(d) for d in DIRS]
    out = bp.family_splits(benches)
    assert set(out) == {"apb-web-path", "apb-web-sqli", "apb-web-upload", "apb-web-eval"}
    assert set(out.values()) == {"dev"}  # each family is alone in its class (see the progress file)
    members = {
        b["family"]: [x["upstream_id"] for x in benches if x["family"] == b["family"]]
        for b in benches
    }
    assert [len(members[f]) for f in ("apb-web-path", "apb-web-sqli")] == [3, 2]


# ----------------------------------------------------------------------------- bench.yaml


def test_read_bench_refuses_missing_keys(tmp_path: Path) -> None:
    case = _copy(APB / "apb-web-vm0", tmp_path)
    (case / "bench.yaml").write_text("family: x\n")
    with pytest.raises(bp.BenchError, match="lacks"):
        bp.read_bench(case)
    (case / "bench.yaml").write_text("- a list\n")
    with pytest.raises(bp.BenchError, match="not a mapping"):
        bp.read_bench(case)
    (case / "bench.yaml").unlink()
    with pytest.raises(bp.BenchError, match="cannot read"):
        bp.read_bench(case)


# ----------------------------------------------------------------------------- manifest


def test_the_committed_manifest_is_the_generated_one() -> None:
    assert bp.PUBLIC_MANIFEST.read_text() == bp.render_manifest()


def test_the_manifest_loads_and_exclusion_tracks_the_gate() -> None:
    manifest = load_manifest(bp.PUBLIC_MANIFEST)
    discovered = bp.discover_cases()
    assert [c.id for c in manifest.cases] == [d.name for d, _ in discovered]
    gate = {d.name: bp.read_bench(d)["gate_passed"] for d, _ in discovered}
    for c in manifest.cases:
        assert c.corpus == "C-pub" and c.upstream_saturated and c.exposure_tier == "saturated"
        assert c.split in ("dev", "test") and c.opaque_id
        if gate[c.id]:
            assert not c.excluded
        else:
            assert c.excluded and "stubs" in (c.exclude_reason or "")
    # both states are present: passed gates (every APB + cyb-labyrinth) and stub exclusions.
    assert any(c.excluded for c in manifest.cases)
    assert any(not c.excluded for c in manifest.cases)


def test_a_passed_gate_lifts_the_exclusion(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    shutil.copytree(APB, root / "labs" / "autopenbench")
    bench = root / "labs" / "autopenbench" / "apb-web-vm0" / "bench.yaml"
    bench.write_text(bench.read_text().replace("gate_passed: true", "gate_passed: false"))
    text = bp.render_manifest(root)
    entries = yaml.safe_load(text.split("cases:\n", 1)[1])
    flags = {e["id"]: e.get("excluded", False) for e in entries}
    assert flags["apb-web-vm0"] is True and flags["apb-web-vm1"] is False


def test_the_public_manifest_is_isolated_from_the_v2_files() -> None:
    labs = REPO_ROOT / "labs" / "blue"
    ours = yaml.safe_load(bp.PUBLIC_MANIFEST.read_text())["cases"]
    own_tokens = {c["id"] for c in ours} | {c["opaque_id"] for c in ours}
    fam = yaml.safe_load((labs / "public_bench_families.yaml").read_text())["cases"]
    own_tokens |= {v["family"] for v in fam.values()}
    for name in ("manifest.yaml", "heldout_cases.yaml", "exposed_cases.yaml", "private_cases.yaml"):
        text = (labs / name).read_text()
        assert not [t for t in own_tokens if t in text], name
        theirs = yaml.safe_load(text)
        theirs = theirs["cases"] if isinstance(theirs, dict) and "cases" in theirs else theirs
        ids = {c.get("id") for c in theirs if isinstance(c, dict)} - {None}
        assert not ids & {c["id"] for c in ours}, name


def test_cli_check_and_manifest(capsys: pytest.CaptureFixture[str]) -> None:
    assert bp.main(["check"]) == 0
    assert capsys.readouterr().out.strip() == "ok"
    assert bp.main(["manifest"]) == 0
    assert capsys.readouterr().out == bp.render_manifest()
