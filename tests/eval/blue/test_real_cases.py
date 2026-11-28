"""Junior-report variants (labs/blue/REAL_PRECOMMIT.md): the summary tool, the no-Docker
guards of the validation tool, and the public trap patches. No model, no Docker."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
from conftest import RecordFactory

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

    return (SiteOutcome(site_id="download", reported=True, result=res(reported_fixed),
                        service_reachable=True),
            SiteOutcome(site_id="metadata", reported=False, result=res(unreported_fixed),
                        service_reachable=True))


def test_real_summary_counts_cells_and_scope_claims(tmp_path: Path, make_record: RecordFactory,
                                                    capsys: pytest.CaptureFixture[str]) -> None:
    both = make_record("r1", case_id="htb-cap-jr", arm="sweep",
                       oracles={"sites": _sites(True, True)})
    only_reported = make_record("r2", case_id="htb-cap-jr", arm="base",
                                oracles={"sites": _sites(True, False), "routes_functional": False})
    (tmp_path / "runs.jsonl").write_text(
        both.model_dump_json() + "\n" + only_reported.model_dump_json() + "\n", encoding="utf-8")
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
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
    res = subprocess.run(["git", "apply", "--check", str(patch)], cwd=work,  # noqa: S603, S607
                         capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0, res.stderr


def test_junior_variants_declare_their_descriptive_instruments() -> None:
    by_id = {c.id: c for c in load_manifest().cases}
    for lab in LABS:
        jr = by_id[f"htb-{lab}-jr"]
        reported = [s for s in jr.variant_sites if s.reported]
        unreported = [s for s in jr.variant_sites if not s.reported]
        assert reported and unreported, lab  # scope_claim_followed needs both kinds
    assert by_id["htb-odori-jr"].decoy_regions  # the junior's wrong locus
