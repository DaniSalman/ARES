# ruff: noqa: S603, S607  (git apply in a throwaway temp directory)
"""``labs/blue/v2_cli.patch``: the ``--runstats`` and ``--rotate-arms`` flags of ``ares eval blue``.

``src/ares/cli.py`` belonged to another session while the v2 work was written, so the wiring is a
patch against the committed blob named in its header (applied AFTER that session commits). This
test applies the patch to that immutable blob in a temp directory and exercises the result with
the same stubs the other CLI tests use: no Docker, no model, no network. Once the patch is applied
to the real ``src/ares/cli.py`` the same checks run against it as well.
"""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from miniapp import mini_case

from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.v2_runstats import RunStatsConfig
from ares.scope import ScopeGuard
from ares.scope.allowlist import load_allowlist
from ares.tooling.runner import GuardedRunner

PATCH = REPO_ROOT / "labs" / "blue" / "v2_cli.patch"
CEILINGS = REPO_ROOT / "configs" / "blue" / "v2-study" / "ceilings.yaml"
BUDGET = REPO_ROOT / "configs" / "blue" / "v2-study" / "budget.yaml"
BLOB = re.compile(r"committed blob ([0-9a-f]{40})")


def _load(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _git(*args: str, cwd: Path | None = None, **kw: Any) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=False, **kw)


def patched_cli(tmp: Path) -> ModuleType:
    """The patch applied to the committed blob it was made against."""
    blob = BLOB.search(PATCH.read_text(encoding="utf-8"))
    assert blob, "the patch header names the blob it was made against"
    content = _git("cat-file", "-p", blob.group(1), cwd=REPO_ROOT)
    assert content.returncode == 0, "the base blob is in the repository's object store"
    target = tmp / "src" / "ares" / "cli.py"
    target.parent.mkdir(parents=True)
    target.write_bytes(content.stdout)
    applied = _git("apply", str(PATCH), cwd=tmp)
    assert applied.returncode == 0, applied.stderr.decode()
    return _load(target, "ares_cli_patched_under_test")


def real_cli_has_the_flags() -> bool:
    return "--runstats" in (REPO_ROOT / "src" / "ares" / "cli.py").read_text(encoding="utf-8")


@pytest.fixture(params=["patched-blob", "applied-in-repo"])
def cli(request: pytest.FixtureRequest, tmp_path: Path) -> ModuleType:
    if request.param == "patched-blob":
        return patched_cli(tmp_path / "blob")
    if not real_cli_has_the_flags():
        pytest.skip("the patch is not applied to src/ares/cli.py yet")
    import ares.cli

    return ares.cli


def test_the_patch_applies_to_its_base_and_only_touches_cli_py() -> None:
    text = PATCH.read_text(encoding="utf-8")
    files = re.findall(r"^\+\+\+ b/(\S+)", text, flags=re.M)
    assert files == ["src/ares/cli.py"]
    assert "\t20" not in text  # no timestamps in the headers


def test_the_patched_file_is_lint_clean(tmp_path: Path) -> None:
    patched_cli(tmp_path)
    ruff = Path(sys.executable).parent / "ruff"
    if not ruff.exists():
        pytest.skip("ruff is not installed next to the interpreter")
    res = subprocess.run([str(ruff), "check", "--no-cache", "--config",
                          str(REPO_ROOT / "pyproject.toml"),
                          str(tmp_path / "src" / "ares" / "cli.py")],
                         capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stdout


def test_the_flags_parse_and_default_off(cli: ModuleType) -> None:
    p = cli.build_parser()
    off = p.parse_args(["eval", "blue"])
    assert off.runstats is None and off.rotate_arms is False
    on = p.parse_args(["eval", "blue", "--runstats", str(CEILINGS), "--rotate-arms"])
    assert on.runstats == str(CEILINGS) and on.rotate_arms is True


class _FakeBackend:
    def __init__(self, runner: Any, *a: Any, **kw: Any) -> None:
        self.runner = runner

    def start(self) -> _FakeBackend:
        return self

    def stop(self) -> None:
        pass


@pytest.fixture
def stubbed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Everything between the flags and ``run_eval`` that needs Docker or the manifest."""
    seen: dict[str, Any] = {}
    manifest = tmp_path / "m.yaml"
    manifest.write_text("cases: []\n")
    seen["manifest"] = manifest
    monkeypatch.setattr("ares.eval.blue.cases.load_manifest",
                        lambda _p: SimpleNamespace(cases=(mini_case(),)))
    monkeypatch.setattr("ares.eval.blue.sandbox.available_runtime", lambda: "docker")
    monkeypatch.setattr("ares.eval.blue.compose.is_compose_case", lambda *_a, **_k: False)
    monkeypatch.setattr("ares.eval.blue.container.DockerSandboxBackend", _FakeBackend)
    monkeypatch.setattr("ares.eval.blue.container.sandbox_factory", lambda *a, **k: None)
    monkeypatch.setattr("ares.eval.blue.container.egress_check", lambda *a, **k: None)
    monkeypatch.setattr("ares.eval.blue.oracles.OracleExecutor", lambda *a, **k: object())

    def capture(cases: Any, cfg: Any, **kw: Any) -> dict[str, Path]:
        seen["cfg"] = cfg
        return {}

    monkeypatch.setattr("ares.eval.blue.run.run_eval", capture)
    monkeypatch.delenv("ARES_MAX_SPEND_USD", raising=False)
    yield seen


def _run(cli: ModuleType, seen: dict[str, Any], tmp: Path, *extra: str) -> int:
    args = cli.build_parser().parse_args([
        "eval", "blue", "--split", "dev", "--manifest", str(seen["manifest"]),
        "--out", str(tmp / "out"), "--arms", "arm-a,arm-b", "--repetitions", "1",
        "--budget", str(BUDGET), "--commit", "abc", *extra])
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    return int(cli._run_blue(args, seen["manifest"], tmp / "out", runner, None))


def test_without_the_flags_the_run_config_is_unchanged(cli: ModuleType, stubbed: dict[str, Any],
                                                       tmp_path: Path) -> None:
    assert _run(cli, stubbed, tmp_path) == 0
    cfg = stubbed["cfg"]
    assert cfg.runstats is None and cfg.rotate_arms is False and cfg.arms == ("arm-a", "arm-b")


def test_the_flags_reach_the_run_config(cli: ModuleType, stubbed: dict[str, Any],
                                        tmp_path: Path) -> None:
    assert _run(cli, stubbed, tmp_path, "--runstats", str(CEILINGS), "--rotate-arms") == 0
    cfg = stubbed["cfg"]
    assert cfg.runstats == RunStatsConfig(max_cost_usd=0.5) and cfg.rotate_arms is True
    assert cfg.budget.max_tokens == 1_700_000  # the study budget file, as --budget gives it


def test_a_bad_ceilings_file_aborts_before_anything_runs(
        cli: ModuleType, stubbed: dict[str, Any], tmp_path: Path,
        capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "ceilings.yaml"
    bad.write_text("max_cost_usd: -1\n")
    assert _run(cli, stubbed, tmp_path, "--runstats", str(bad)) == 2
    assert "ABORTED: invalid ceilings file" in capsys.readouterr().err
    assert "cfg" not in stubbed  # run_eval was never reached


def test_the_git_binary_is_available() -> None:
    assert shutil.which("git"), "the patch test applies the patch with git"
