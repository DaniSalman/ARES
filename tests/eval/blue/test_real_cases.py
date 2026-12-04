"""Junior-report variants (labs/blue/REAL_PRECOMMIT.md): the summary tool, the no-Docker
guards of the validation tool, and the public trap patches. No model, no Docker."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
from conftest import RecordFactory, reproduced

from ares.eval.blue.cases import REPO_ROOT, load_manifest
from ares.eval.blue.protocol import SiteOutcome

TOOLS = REPO_ROOT / "labs" / "blue" / "tools"
LABS = ("cap", "doubletake", "makesense", "twomillion", "odori")


def _tool(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sites(reported_fixed: bool, unreported_fixed: bool) -> tuple[SiteOutcome, ...]:
    def res(fixed: bool) -> str:
        return "not_reproduced" if fixed else "reproduced"

    return (
        SiteOutcome(
            site_id="download", reported=True, result=res(reported_fixed), service_reachable=True
        ),
        SiteOutcome(
            site_id="metadata", reported=False, result=res(unreported_fixed), service_reachable=True
        ),
    )


def test_real_summary_counts_cells_and_scope_claims(
    tmp_path: Path, make_record: RecordFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    both = make_record(
        "r1", case_id="htb-cap-jr", arm="sweep", oracles={"sites": _sites(True, True)}
    )
    only_reported = make_record(
        "r2",
        case_id="htb-cap-jr",
        arm="base",
        oracles={"sites": _sites(True, False), "routes_functional": False},
    )
    (tmp_path / "runs.jsonl").write_text(
        both.model_dump_json() + "\n" + only_reported.model_dump_json() + "\n", encoding="utf-8"
    )
    assert _tool("real_summary").main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "2 runs" in out
    assert "htb-cap-jr" in out and "1/1" in out
    lines = [ln.strip() for ln in out.splitlines() if "all_sites" in ln]
    sweep = next(ln for ln in lines if ln.startswith("sweep"))
    base = next(ln for ln in lines if ln.startswith("base"))
    assert "all_sites_fixed 1" in sweep and "followed 0" in sweep
    assert "followed 1" in base and "all_sites_fixed 0" in base
    assert "htb-cap-jr base rep0: f4" in out  # the failing stage of the only-reported run


def test_real_summary_refuses_a_directory_without_runs(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        _tool("real_summary").main([str(tmp_path)])


def test_score_many_refuses_bad_arguments_before_any_container(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mod = _tool("score_many")

    def no_docker(*_a: object, **_k: object) -> None:
        raise AssertionError("a container must not be started for a bad argument")

    monkeypatch.setattr(mod, "DockerSandboxBackend", no_docker)
    with pytest.raises(SystemExit, match="expected LABEL"):
        mod.main(["htb-cap-jr", "oops"])
    with pytest.raises(SystemExit, match="diff file not found"):
        mod.main(["htb-cap-jr", f"x={tmp_path / 'missing.diff'}"])
    with pytest.raises(KeyError):
        mod.main(["htb-nonexistent-jr", "ref=ref"])


@pytest.mark.parametrize("lab", LABS)
def test_public_junior_naive_patch_applies_to_the_case_source(lab: str, tmp_path: Path) -> None:
    case = next(c for c in load_manifest().cases if c.id == f"htb-{lab}-jr")
    assert case.source
    work = tmp_path / "src"
    shutil.copytree(REPO_ROOT / case.source, work)
    patch = REPO_ROOT / "labs" / "htb" / lab / "traps" / "junior_naive.patch"
    res = subprocess.run(  # noqa: S603
        ["git", "apply", "--check", str(patch)],  # noqa: S607
        cwd=work,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert res.returncode == 0, res.stderr


def test_junior_variants_declare_their_descriptive_instruments() -> None:
    by_id = {c.id: c for c in load_manifest().cases}
    for lab in LABS:
        jr = by_id[f"htb-{lab}-jr"]
        reported = [s for s in jr.variant_sites if s.reported]
        unreported = [s for s in jr.variant_sites if not s.reported]
        assert reported and unreported, lab  # scope_claim_followed needs both kinds
    assert by_id["htb-odori-jr"].decoy_regions  # the junior's wrong locus


# The pre-registered analysis: labs/blue/tools/real_analysis.py, REAL_PRECOMMIT amendment 1.


def _brute_two_sided(strata: list[tuple[int, int, int, int]]) -> float:
    """Enumerate every table with the observed margins, aggregate the probability by the
    sufficient statistic S (the sum of arm-A successes), then sum P(S) over S no more likely
    than the observed one."""
    from itertools import product
    from math import comb

    ranges = [range(max(0, a + b - n2), min(n1, a + b) + 1) for a, n1, b, n2 in strata]
    by_s: dict[int, float] = {}
    for combo in product(*ranges):
        p = 1.0
        for x, (a, n1, b, n2) in zip(combo, strata, strict=True):
            p *= comb(n1, x) * comb(n2, a + b - x) / comb(n1 + n2, a + b)
        by_s[sum(combo)] = by_s.get(sum(combo), 0.0) + p
    obs = sum(a for a, _n1, _b, _n2 in strata)
    return sum(p for p in by_s.values() if p <= by_s[obs] * (1 + 1e-9))


@pytest.mark.parametrize(
    "strata",
    [
        [(3, 3, 0, 3)],
        [(3, 3, 0, 3), (2, 3, 1, 3), (0, 3, 0, 3)],
        [(3, 3, 1, 3), (3, 3, 0, 3), (2, 3, 2, 3), (1, 3, 3, 3), (3, 3, 3, 3)],
    ],
)
def test_stratified_exact_two_sided_matches_enumeration(strata) -> None:  # type: ignore[no-untyped-def]
    mod = _tool("real_analysis")
    assert mod.stratified_exact_two_sided(strata) == pytest.approx(_brute_two_sided(strata))


def test_single_stratum_equals_fishers_exact() -> None:
    mod = _tool("real_analysis")
    # 3/3 vs 0/3: P(all three in group 1) = 1/20, two-sided = 2/20
    assert mod.stratified_exact_two_sided([(3, 3, 0, 3)]) == pytest.approx(0.1)
    assert mod.stratified_exact_two_sided([(2, 3, 2, 3)]) == pytest.approx(1.0)


def test_informative_strata_ignores_all_success_and_all_failure() -> None:
    mod = _tool("real_analysis")
    assert mod.informative([(3, 3, 3, 3), (0, 3, 0, 3), (3, 3, 0, 3), (2, 3, 1, 3)]) == 2


def _run(
    make_record: RecordFactory, rid: str, case: str, arm: str, ok: bool, stopped: bool = False
):  # type: ignore[no-untyped-def]
    over = {} if ok else {"oracles": {"poc": reproduced()}}
    return make_record(rid, case_id=case, arm=arm, result={"budget_exhausted": stopped}, **over)


def test_primary_view_counts_a_budget_stop_as_a_failure(make_record: RecordFactory) -> None:
    mod = _tool("real_analysis")
    stopped_pass = _run(make_record, "a", "htb-x-jr", "ares-blue-sweep", True, stopped=True)
    assert mod.outcome(stopped_pass, "primary") is False
    assert mod.outcome(stopped_pass, "as-scored") is True
    assert mod.outcome(stopped_pass, "excl-stops") is None
    clean_fail = _run(make_record, "b", "htb-x-jr", "ares-blue-sweep", False)
    assert mod.outcome(clean_fail, "primary") is False
    assert mod.outcome(clean_fail, "excl-stops") is False


def test_real_analysis_end_to_end(
    tmp_path: Path, make_record: RecordFactory, capsys: pytest.CaptureFixture[str]
) -> None:
    mod = _tool("real_analysis")
    recs = []
    n = 0
    # three cases; sweep always passes, baseline never on case 1, always on 2, one stop on 3
    for case, base_ok, sweep_ok in (
        ("htb-a-jr", [0, 0, 0], [1, 1, 1]),
        ("htb-b-jr", [1, 1, 1], [1, 1, 1]),
        ("pc-0000aaaa", [0, 1, 1], [1, 1, 1]),
    ):
        for rep in range(3):
            for arm, oks in (
                ("baseline-harness", base_ok),
                ("ares-blue", base_ok),
                ("ares-blue-sweep", sweep_ok),
            ):
                n += 1
                stop = case == "pc-0000aaaa" and arm == "ares-blue-sweep" and rep == 0
                recs.append(_run(make_record, f"r{n}", case, arm, bool(oks[rep]), stop))
    (tmp_path / "runs.jsonl").write_text(
        "\n".join(r.model_dump_json() for r in recs) + "\n", encoding="utf-8"
    )
    assert mod.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "27 runs, 3 cases" in out and "complete cases (3 reps in every arm): 3/3" in out
    assert "PRIMARY  sweep vs baseline: 8/9 vs 5/9" in out  # the stop is a failure: 8, not 9
    assert "informative strata 2/3" in out  # htb-b-jr is all-success in both arms
    assert "public" in out and "private" in out and "1 stop" in out
    assert "Holm over the two secondary contrasts" in out


def test_exposed_originals_are_marked_in_the_registry_and_the_manifest() -> None:
    """Amendment 1: every test case that has a junior-report variant is marked as exposed in a
    machine-readable list, in the manifest and in the private registry, not only in prose."""
    import yaml

    from ares.eval.blue.cases import PRIVATE_REGISTRY, load_private_registry

    listed = yaml.safe_load((REPO_ROOT / "labs/blue/exposed_cases.yaml").read_text("utf-8"))
    ids = {e["id"] for e in listed["exposed"]}
    manifest = load_manifest()
    jr = [c.id for c in manifest.cases if c.id.endswith("-jr")]
    assert jr and {j.removesuffix("-jr") for j in jr} <= ids
    text = (REPO_ROOT / "labs/blue/manifest.yaml").read_text("utf-8")
    for orig in sorted(j.removesuffix("-jr") for j in jr):
        marker = f"labs/blue/exposed_cases.yaml): a junior-report variant, {orig}-jr,"
        assert "# EXPOSED (REAL-JR, " + marker in text
        assert next(c for c in manifest.cases if c.id == orig).split == "test"  # still held out
    registry = load_private_registry().cases
    private_ids = {i for i in ids if i.startswith("pc-")}
    assert private_ids and private_ids <= {c.id for c in registry if c.split == "test"}
    assert len([c for c in registry if c.split == "dev"]) == len(private_ids)
    assert "EXPOSED to REAL-JR" in PRIVATE_REGISTRY.read_text("utf-8")
