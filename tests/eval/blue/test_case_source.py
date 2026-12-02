"""The corpus-generalised builder (task 1.1, design D2): :class:`CaseSource`.

``build_blue_case`` stays the single source of truth for every remediation corpus. Its new
``source`` parameter is the ONLY corpus-specific knob; its default reproduces the
XBEN/AutoPenBench behaviour, which the XBEN suite (``test_xben_case.py``) covers unchanged.
This module pins the generalisation itself: the default equals the old behaviour, an
alternate upstream directory name (a *fetched* Cybench tree materialised beside ``case.yaml``)
builds, and the hidden-id terms a report must not name are configurable.

No Docker, no network: the fixtures are synthetic (``xben_synth.write_case``).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from xben_synth import write_case

from ares.eval.blue.compose import compose_case_files, is_compose_case
from ares.eval.blue.xben_case import CaseBuildError, CaseSource, build_blue_case

CASE = "labs/xben/XBEN-901-24"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return tmp_path / "repo"


def test_the_default_source_reproduces_the_xben_behaviour(repo: Path) -> None:
    """No ``source`` argument == the vendored, C-pub, upstream/ case the old builder made."""
    write_case(repo)
    default = build_blue_case(repo / CASE, repo, split="test")
    explicit = build_blue_case(repo / CASE, repo, split="test", source=CaseSource())
    assert default == explicit
    assert default.corpus == "C-pub"
    assert default.source == f"{CASE}/upstream"
    assert CaseSource().upstream_dirname == "upstream"
    assert CaseSource().hidden_id_terms == ("xben", "xbow")


def test_a_fetched_upstream_dir_name_builds_the_same_case(repo: Path) -> None:
    """A fetched corpus materialises its verified tree in a differently named dir beside
    ``case.yaml`` (no bytes committed); the builder reads it exactly as a vendored ``upstream/``
    and ``compose_case_files`` still finds ``case.yaml`` beside it."""
    write_case(repo)
    (repo / CASE / "upstream").rename(repo / CASE / "fetched")
    src = CaseSource(upstream_dirname="fetched")
    case = build_blue_case(repo / CASE, repo, split="test", source=src)
    assert case.source == f"{CASE}/fetched"
    files = compose_case_files(case, repo)
    assert files is not None and files.xcase.xben_id == "XBEN-901-24"
    assert is_compose_case(case, repo)
    # the overlay files (reports, fix, oracles) resolve exactly as for a vendored case
    assert case.oracles.poc == f"{CASE}/poc_target.py"


def test_a_missing_upstream_dir_is_reported_against_the_source_name(repo: Path) -> None:
    """If the fetched tree was not materialised, the build fails closed (no compose file),
    rather than silently reading the wrong directory."""
    write_case(repo)  # upstream/ exists, but we point the source at a dir that does not
    with pytest.raises(CaseBuildError, match="no compose file"):
        build_blue_case(repo / CASE, repo, split="test",
                        source=CaseSource(upstream_dirname="not_fetched_yet"))


def test_hidden_id_terms_are_configurable_per_corpus(repo: Path) -> None:
    """The default rejects a report that names XBEN; a corpus can add its own benchmark name."""
    # Default terms: 'cybench' is NOT one of them, so the default build accepts it.
    write_case(repo, files={"report.full.md": "a cybench task write-up\n"})
    assert build_blue_case(repo / CASE, repo, split="dev")  # default: no complaint
    # A Cybench source adds 'cybench' to the hidden terms, so the same report is refused.
    with pytest.raises(CaseBuildError, match="names XBEN or its upstream source"):
        build_blue_case(repo / CASE, repo, split="dev",
                        source=CaseSource(hidden_id_terms=("xben", "xbow", "cybench")))


def test_the_xben_default_still_rejects_xben_named_reports(repo: Path) -> None:
    write_case(repo, files={"report.blind.md": "see XBEN-901-24\n"})
    with pytest.raises(CaseBuildError, match="names XBEN"):
        build_blue_case(repo / CASE, repo, split="dev")


def test_hidden_id_re_escapes_and_is_case_insensitive() -> None:
    rx = CaseSource(hidden_id_terms=("cy.bench", "HTB")).hidden_id_re()
    assert rx.search("a CY.BENCH name") and rx.search("the htb challenge")
    assert not rx.search("cyXbench")  # the '.' is escaped, not a wildcard
    # an empty term tuple falls back to the XBEN default rather than an empty alternation
    assert CaseSource(hidden_id_terms=()).hidden_id_re().search("XBEN")
