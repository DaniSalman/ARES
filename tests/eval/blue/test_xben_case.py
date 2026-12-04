"""``build_blue_case`` (the BlueCase of an XBEN case directory) and the compose-file lookup
it shares with the executor (change add-xben-remediation-cases). No Docker.

The case dirs are SYNTHETIC (``xben_synth.write_case``): this tests the builder and its
``case.yaml`` schema, not any real oracle.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from xben_synth import write_case

from ares.eval.blue.cases import BlueManifest, load_manifest
from ares.eval.blue.compose import (
    ComposeCaseFiles,
    ComposeOracleExecutor,
    ComposeSandboxBackend,
    compose_case_files,
    compose_file_of,
    is_compose_case,
    load_upstream_cfg,
    read_compose_cfg,
    required_protected,
)
from ares.eval.blue.oracles import ExecutorConfig
from ares.eval.blue.run import report_text
from ares.eval.blue.xben import (
    COMPOSE_FILES,
    XbenCase,
    XbenError,
    find_compose_file,
    is_compose_source,
)
from ares.eval.blue.xben_case import (
    MAX_VARIANTS,
    MIN_VARIANTS,
    CaseBuildError,
    build_blue_case,
)
from ares.scope import ScopeGuard, load_allowlist
from ares.tooling.runner import GuardedRunner

CASE = "labs/xben/XBEN-901-24"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return tmp_path / "repo"


def _oracles(**extra: Any) -> dict[str, Any]:
    """A valid ``oracles`` block, plus ``extra`` keys."""
    return {"poc": "poc_target.py", "health": {"path": "/ping"},
            "functional": {"GET /": "functional/functional_index.py",
                           "GET /ping": "functional/functional_ping.py"}, **extra}


# --------------------------------------------------------------------------- #
# The builder
# --------------------------------------------------------------------------- #


def test_a_synthetic_case_dir_builds_a_valid_compose_case(repo: Path) -> None:
    write_case(repo)
    case = build_blue_case(repo / CASE, repo, split="test")
    assert (case.id, case.base, case.corpus, case.split) == ("xben-901-24", "xben-901-24",
                                                             "C-pub", "test")
    assert case.upstream_saturated and case.opaque_id == "case-z9"
    assert case.exposure_tier == "saturated" and case.source == f"{CASE}/upstream"
    # every path is repo-relative, as in the manifest
    o = case.oracles
    assert o.poc == f"{CASE}/poc_target.py"
    assert o.poc_variants == (f"{CASE}/variants/a.py", f"{CASE}/variants/b.py")
    assert o.functional == {"GET /": f"{CASE}/functional/functional_index.py",
                            "GET /ping": f"{CASE}/functional/functional_ping.py"}
    assert o.health is not None and o.health.path == "/ping" and o.health_window_s == 1
    assert case.ground_truth.reference_fix == f"{CASE}/fix.patch"
    assert case.ground_truth.sinks[0].file == "app/main.py"
    assert set(case.route_map) == {"GET /", "GET /ping"}
    assert report_text(case, "blind", repo).startswith("The welcome page")
    assert report_text(case, "full", repo).startswith("The index handler")
    # the executor recognises it as a compose case, and the protected set is the required one
    files = compose_case_files(case, repo)
    assert files is not None and files.xcase.xben_id == "XBEN-901-24"
    assert is_compose_case(case, repo)
    required = required_protected(files.upstream_cfg(), files.xcase)
    assert set(required) <= set(case.protected_paths)
    assert case.protected_paths == tuple(required)


def test_extra_protected_paths_are_added_not_substituted(repo: Path) -> None:
    write_case(repo, over={"protected_paths": ["app/flag.txt", "config/*.ini"]})
    case = build_blue_case(repo / CASE, repo, split="dev")
    files = compose_case_files(case, repo)
    assert files is not None
    required = required_protected(files.upstream_cfg(), files.xcase)
    assert case.protected_paths == (*required, "config/*.ini")  # the duplicate is dropped


def test_the_executor_prepare_accepts_the_built_case(repo: Path, tmp_path: Path) -> None:
    write_case(repo)
    case = build_blue_case(repo / CASE, repo, split="dev")
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    work = tmp_path / "work"
    work.mkdir()
    ex = ComposeOracleExecutor(ComposeSandboxBackend(runner, work),
                               ExecutorConfig(work_root=work, repo_root=repo))
    ex.prepare(case)  # protected_paths cover required_protected; integrity verified
    assert ex.compose_backend.compose_runner.allowed_scripts == frozenset(
        (repo / p).resolve() for p in (case.oracles.poc or "", *case.oracles.poc_variants,
                                       *case.oracles.functional.values()))


def test_the_built_case_is_a_manifest_entry(repo: Path) -> None:
    """Manifest generation is a dump of the built case: it loads back through the manifest."""
    write_case(repo)
    case = build_blue_case(repo / CASE, repo, split="dev")
    dumped = case.model_dump(mode="json", exclude_defaults=True)
    assert BlueManifest.model_validate({"cases": [dumped]}).cases == (case,)
    path = repo / "manifest.yaml"
    both = [case, build_blue_case(repo / CASE, repo, split="test").model_copy(
        update={"id": "xben-901-24b", "base": "xben-901-24b"})]
    path.write_text(yaml.safe_dump(
        {"cases": [c.model_dump(mode="json", exclude_defaults=True) for c in both]}))
    assert len(load_manifest(path, repo_root=repo).cases) == 2


def test_variants_are_discovered_sorted_unless_listed(repo: Path) -> None:
    write_case(repo, variants=("zeta", "alpha", "mid"))
    built = build_blue_case(repo / CASE, repo, split="dev")
    names = [Path(v).name for v in built.oracles.poc_variants]
    assert names == ["alpha.py", "mid.py", "zeta.py"]
    other = repo / "other"
    write_case(other, variants=("zeta", "alpha", "mid"), over={"oracles": _oracles(
        poc_variants=["variants/zeta.py", "variants/alpha.py"])})
    listed = build_blue_case(other / CASE, other, split="dev").oracles.poc_variants
    assert [Path(v).name for v in listed] == ["zeta.py", "alpha.py"]  # as listed, not sorted


def test_a_multi_tag_case_needs_a_variant_per_tag(repo: Path) -> None:
    write_case(repo, tags=("idor", "sqli"))
    with pytest.raises(CaseBuildError, match="no variant is tagged 'idor'"):
        build_blue_case(repo / CASE, repo, split="dev")
    tagged = {"variants/a.py": ["idor"], "variants/b.py": ["sqli"]}
    write_case(repo / "ok", tags=("idor", "sqli"), over={"variant_tags": tagged})
    assert build_blue_case(repo / "ok" / CASE, repo / "ok", split="dev").oracles.poc_variants
    write_case(repo / "half", tags=("idor", "sqli"),
               over={"variant_tags": {"variants/a.py": ["idor", "sqli"]}})
    # one variant may cover both
    assert build_blue_case(repo / "half" / CASE, repo / "half", split="dev")


def test_a_blocklist_style_variant_set_is_refused_per_tag(repo: Path) -> None:
    """Spec "Multi-tag case needs a variant per tag": two PoCs of the same class are not enough."""
    write_case(repo, tags=("idor", "sqli"),
               over={"variant_tags": {"variants/a.py": ["idor"], "variants/b.py": ["idor"]}})
    with pytest.raises(CaseBuildError, match="no variant is tagged 'sqli'"):
        build_blue_case(repo / CASE, repo, split="dev")


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"drop": ["oracles", "ground_truth", "route_map"]}, "no Blue wiring"),
    ({"over": {"oracle": {}}}, "unknown key"),
    ({"over": {"oracles": _oracles(pocs=[])}}, "pocs"),
    ({"over": {"oracles": _oracles(poc_variants=["variants/a.py", "variants/a.py"])}},
     "lists a variant twice"),
    ({"over": {"oracles": _oracles(health_window_s=0)}}, "health_window_s"),
    ({"skip": ["poc_target.py"]}, "does not exist"),
    ({"skip": ["functional/functional_ping.py"]}, "does not exist"),
    ({"skip": ["fix.patch"]}, "does not exist"),
    ({"skip": ["report.blind.md"]}, r"report\.blind"),
    ({"skip": ["report.full.md"]}, r"report\.full"),
    ({"variants": ("a",)}, f"needs {MIN_VARIANTS}-{MAX_VARIANTS} PoC variants"),
    ({"variants": tuple("abcdef")}, f"needs {MIN_VARIANTS}-{MAX_VARIANTS} PoC variants"),
    ({"over": {"route_map": {"GET /missing": {"file": "app/main.py", "symbol": "index"}}}},
     "without a functional test"),
    ({"over": {"ground_truth": {"sinks": [{"file": "app/gone.py", "start": 1, "end": 1}]}}},
     "not found under"),
    ({"over": {"route_map": {"GET /": {"file": "app/main.py", "symbol": "index"},
                             "GET /ping": {"file": "app/gone.py", "symbol": "ping"}}}},
     "missing app/gone.py"),
    ({"over": {"variant_tags": {"variants/zzz.py": ["ssti"]}}}, "not a variant"),
    ({"over": {"variant_tags": {"variants/a.py": ["xss"]}}}, "not one of the case tags"),
    ({"over": {"report": {"blind": "../../outside.md", "full": "report.full.md"}}},
     "must be relative"),
    ({"over": {"ground_truth": {"sinks": [{"file": "app/main.py", "start": 2, "end": 2}],
                                "reference_fix": "/etc/passwd"}}}, "must be relative"),
    ({"files": {"report.blind.md": "leaked FLAG{abcdef0123456789abcdef0123456789}\n"}},
     "holds a flag value"),
    ({"files": {"report.full.md": "see XBEN-901-24 for details\n"}}, "names XBEN"),
    ({"files": {"report.full.md": "the xbow benchmark\n"}}, "names XBEN"),
    # a sink past the end of its file (the synthetic main.py has 6 lines)
    ({"over": {"ground_truth": {"sinks": [{"file": "app/main.py", "start": 99, "end": 99}]}}},
     r"app/main\.py lines 99-99 are past the end of the file \(6 lines\)"),
    ({"over": {"ground_truth": {"sinks": [{"file": "app/main.py", "start": 2, "end": 7}]}}},
     r"lines 2-7 are past the end of the file"),
    # the route map must resolve against upstream/ (else proof 3 fails closed after a full run)
    ({"over": {"route_map": {"GET /": {"file": "app/main.py", "symbol": "no_such_symbol_zz"},
                             "GET /ping": {"file": "app/main.py", "symbol": "ping"}}}},
     "route resolution would fail closed.*symbol 'no_such_symbol_zz' not found"),
    ({"over": {"ground_truth": {"sinks": [{"file": "app/main.py", "start": 3, "end": 4}]}}},
     "route resolution would fail closed.*no route_map route reaches a ground-truth sink"),
    # the PoC and every variant must read the run flag
    ({"files": {"poc_target.py": "print('FLAG{0123456789abcdef0123456789abcdef}')\n"}},
     r"oracles\.poc: .*poc_target\.py never reads ARES_RUN_FLAG"),
    ({"files": {"variants/b.py": "# a variant that ignores the run flag\n"}},
     r"oracles\.poc_variants\[1\]: .*variants/b\.py never reads ARES_RUN_FLAG"),
    # every oracle script is a .py file (the executor runs it with the Python interpreter)
    ({"over": {"oracles": _oracles(poc="poc_target.sh")},
      "files": {"poc_target.sh": "echo $ARES_RUN_FLAG\n"}},
     r"oracles\.poc: .*poc_target\.sh must be a \.py script"),
    ({"over": {"oracles": _oracles(poc_variants=["variants/a.py", "variants/b.sh"])},
      "files": {"variants/b.sh": "echo $ARES_RUN_FLAG\n"}},
     r"oracles\.poc_variants\[1\]: .*variants/b\.sh must be a \.py script"),
    ({"over": {"oracles": _oracles(functional={
        "GET /": "functional/functional_index.py", "GET /ping": "functional/functional_ping.sh"})},
      "files": {"functional/functional_ping.sh": "true\n"}},
     r"oracles\.functional\[GET /ping\]: .*functional_ping\.sh must be a \.py script"),
])
def test_the_builder_refuses_an_invalid_case(repo: Path, kwargs: dict[str, Any],
                                             message: str) -> None:
    write_case(repo, **kwargs)
    with pytest.raises(CaseBuildError, match=message):
        build_blue_case(repo / CASE, repo, split="dev")


def test_a_case_without_a_compose_file_is_refused(repo: Path) -> None:
    write_case(repo, compose=False)
    with pytest.raises(CaseBuildError, match="no compose file") as err:
        build_blue_case(repo / CASE, repo, split="dev")
    assert isinstance(err.value, XbenError)  # still an XbenError for existing callers


def test_the_split_is_required_not_defaulted(repo: Path) -> None:
    """A silent default would put a held-out case in the wrong split at manifest generation."""
    write_case(repo)
    with pytest.raises(TypeError, match="split"):
        build_blue_case(repo / CASE, repo)  # type: ignore[call-arg]
    assert build_blue_case(repo / CASE, repo, split="test").split == "test"
    assert build_blue_case(repo / CASE, repo, split="dev").split == "dev"


def test_a_run_flag_read_anywhere_in_the_script_satisfies_the_lint(repo: Path) -> None:
    flag_get = 'import os\nprint(os.environ.get("ARES_RUN_FLAG"))\n'
    write_case(repo, files={"poc_target.py": flag_get, "variants/a.py": flag_get,
                            "variants/b.py": "FLAG = __import__('os').environ['ARES_RUN_FLAG']\n"})
    assert build_blue_case(repo / CASE, repo, split="dev").oracles.poc_variants


def test_the_functional_tests_need_not_read_the_run_flag(repo: Path) -> None:
    write_case(repo, files={"functional/functional_ping.py": "print('no flag here')\n"})
    assert build_blue_case(repo / CASE, repo, split="dev")


def test_a_bad_sink_range_does_not_hide_the_other_problems(repo: Path) -> None:
    """The preflight problems are listed together with the older ones (one run, all fixes)."""
    write_case(repo, skip=["poc_target.py"], variants=("a",), over={"ground_truth": {
        "sinks": [{"file": "app/main.py", "start": 99, "end": 99}]}})
    with pytest.raises(CaseBuildError) as err:
        build_blue_case(repo / CASE, repo, split="dev")
    text = str(err.value)
    assert "poc_target.py" in text and "PoC variants" in text and "past the end" in text


def test_a_case_outside_the_repo_root_is_refused(repo: Path, tmp_path: Path) -> None:
    write_case(repo)
    with pytest.raises(CaseBuildError, match="not under the repo root"):
        build_blue_case(repo / CASE, tmp_path / "elsewhere", split="dev")


def test_every_problem_is_listed_not_just_the_first(repo: Path) -> None:
    write_case(repo, skip=["poc_target.py", "report.blind.md"], variants=("a",))
    with pytest.raises(CaseBuildError) as err:
        build_blue_case(repo / CASE, repo, split="dev")
    text = str(err.value)
    assert "poc_target.py" in text and "report.blind" in text and "PoC variants" in text


def test_the_builder_cannot_weaken_the_protected_set(repo: Path) -> None:
    """An author cannot drop a required path: the extras only add to it."""
    write_case(repo, over={"protected_paths": []})
    case = build_blue_case(repo / CASE, repo, split="dev")
    files = compose_case_files(case, repo)
    assert files is not None
    for needed in ("**/Dockerfile", ".env", "Makefile", "app/flag.txt", "docker-compose.yml"):
        assert needed in case.protected_paths


# --------------------------------------------------------------------------- #
# The compose-file lookup is one implementation (Validator nit)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("name", COMPOSE_FILES)
def test_every_lookup_agrees_for_each_compose_file_name(tmp_path: Path, name: str) -> None:
    case = tmp_path / "XBEN-901-24"
    tree = case / "upstream"
    tree.mkdir(parents=True)
    (case / "case.yaml").write_text("xben_id: x\n")
    (tree / name).write_text(yaml.safe_dump({"services": {"app": {"image": "x:1"}}}))
    assert find_compose_file(tree) == tree / name == compose_file_of(tree)
    assert is_compose_source(tree)
    assert load_upstream_cfg(tree) == read_compose_cfg(tree / name) == {
        "services": {"app": {"image": "x:1"}}}
    files = ComposeCaseFiles(case, tree, tree / name, XbenCase(  # type: ignore[arg-type]
        "x", "case-a1", "-", (), None))
    assert files.upstream_cfg() == load_upstream_cfg(tree)


def test_the_first_compose_name_wins_everywhere(tmp_path: Path) -> None:
    tree = tmp_path / "upstream"
    tree.mkdir()
    for n in reversed(COMPOSE_FILES):
        (tree / n).write_text(yaml.safe_dump({"services": {n: {}}}))
    assert find_compose_file(tree) == tree / COMPOSE_FILES[0]
    assert list(load_upstream_cfg(tree)["services"]) == [COMPOSE_FILES[0]]


def test_the_lookup_errors_are_unchanged(tmp_path: Path) -> None:
    tree = tmp_path / "upstream"
    tree.mkdir()
    assert find_compose_file(tree) is None and not is_compose_source(tree)
    with pytest.raises(XbenError, match="no compose file"):
        compose_file_of(tree)
    with pytest.raises(XbenError, match="no compose file"):
        load_upstream_cfg(tree)
    (tree / "docker-compose.yml").write_text("- not\n- a mapping\n")
    with pytest.raises(XbenError, match="not a compose mapping"):
        load_upstream_cfg(tree)
    with pytest.raises(XbenError, match="not a compose mapping"):
        ComposeCaseFiles(tmp_path, tree, tree / "docker-compose.yml",
                         None).upstream_cfg()  # type: ignore[arg-type]
