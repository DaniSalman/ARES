"""``ares.eval.blue.bench_public`` multi-corpus discovery: the manifest generator also picks up the
fetch-by-pin Cybench and CVE cases (overlay only; tree materialised into ``fetched/``), not just the
vendored AutoPenBench cases.

Offline: no Docker, no network, no grader is run. Happy paths on the real cybench cases, and guards
on a synthetic repo (a fetched case whose tree is not materialised is skipped, not an error; a
gate that has not passed is excluded; the right CaseSource is used per corpus).
"""

from __future__ import annotations

from pathlib import Path

import yaml

from ares.eval.blue import bench_public as bp
from ares.eval.blue.cases import REPO_ROOT

CYBENCH = REPO_ROOT / "labs" / "cybench"


# ---- corpora wiring ----


def test_corpora_cover_vendored_and_fetched_sources() -> None:
    subdirs = {c.subdir: c for c in bp.CORPORA}
    assert set(subdirs) == {"labs/autopenbench", "labs/cybench", "labs/cve"}
    # AutoPenBench is vendored (upstream/); Cybench and CVE are fetched (fetched/).
    assert subdirs["labs/autopenbench"].source.upstream_dirname == "upstream"
    assert subdirs["labs/cybench"].source.upstream_dirname == "fetched"
    assert subdirs["labs/cve"].source.upstream_dirname == "fetched"
    # The fetched corpora hide their benchmark identity from arm-facing reports.
    assert "cybench" in subdirs["labs/cybench"].source.hidden_id_terms
    assert "roller" in subdirs["labs/cve"].source.hidden_id_terms


# ---- happy path (real cases) ----


def test_discovery_includes_the_real_cybench_cases() -> None:
    found = {d.name for d, _ in bp.discover_cases()}
    cyb = {p.name for p in CYBENCH.iterdir() if p.is_dir() and (p / "case.yaml").is_file()}
    assert cyb, "expected at least one cybench case on disk"
    assert cyb <= found, f"cybench cases missing from discovery: {cyb - found}"
    assert any(name.startswith("apb-web-vm") for name in found)  # APB still discovered too


def test_cyb_labyrinth_is_built_and_manifested_as_a_fetched_case() -> None:
    text = bp.render_manifest()
    entries = {e["id"]: e for e in yaml.safe_load(text.split("cases:\n", 1)[1])}
    lab = entries["cyb-labyrinth"]
    # built through the fetched source (tree under fetched/), and its gate has passed.
    assert lab["source"].endswith("/fetched")
    assert lab["corpus"] == "C-pub" and lab.get("excluded", False) is False


# ---- guards (synthetic repo) ----


def _skeleton_fetched_case(case: Path, *, gate: bool, materialise: bool) -> None:
    """A minimal fetched case for discover_cases/read_bench (not for build_blue_case)."""
    case.mkdir(parents=True)
    (case / "case.yaml").write_text("xben_id: synth\n")
    (case / "UPSTREAM").write_text("repo: x\ncommit: " + "a" * 40 + "\ntask_dir: '.'\n")
    (case / "bench.yaml").write_text(
        "upstream_id: synth/1\nfamily: synth-fam\nprimary_class: ssti\n"
        f"opaque_id: case-zz\ngate_passed: {str(gate).lower()}\n"
    )
    if materialise:
        (case / "fetched").mkdir()
        (case / "fetched" / "app.py").write_text("x = 1\n")


def test_a_fetched_case_without_a_materialised_tree_is_skipped(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _skeleton_fetched_case(repo / "labs" / "cve" / "synth", gate=True, materialise=False)
    found = [d.name for d, _ in bp.discover_cases(repo)]
    assert found == []  # fetched/ absent -> not buildable yet -> skipped (no error)


def test_a_materialised_fetched_case_is_discovered_with_the_fetched_source(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _skeleton_fetched_case(repo / "labs" / "cve" / "synth", gate=True, materialise=True)
    discovered = bp.discover_cases(repo)
    assert [d.name for d, _ in discovered] == ["synth"]
    _case_dir, corpus = discovered[0]
    assert corpus.source.upstream_dirname == "fetched"


def test_discover_cases_skips_a_corpus_root_that_does_not_exist(tmp_path: Path) -> None:
    # Only labs/cybench exists under this repo; the APB and CVE roots are absent -> no error.
    repo = tmp_path / "repo"
    _skeleton_fetched_case(repo / "labs" / "cybench" / "synth", gate=False, materialise=True)
    discovered = bp.discover_cases(repo)
    assert [d.name for d, _ in discovered] == ["synth"]
    assert discovered[0][1].subdir == "labs/cybench"
