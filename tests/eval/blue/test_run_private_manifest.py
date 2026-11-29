"""``ares eval blue --private-manifest`` on the RUN path (pre-freeze fix B1).

A private-only run: the held-out cases' files live outside this repository, so the
oracle executor and the sandbox backend are rooted at the private manifest's
directory, and the run's records must be written outside the repository too. No
model call, no container: the backend, executor and ``run_eval`` are replaced by
recorders, and only synthetic data is used (never a real private case).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from ares.cli import main
from ares.eval.blue import cases as blue_cases
from ares.eval.blue.cases import REPO_ROOT


def _args(private: Path, out: Path, tmp_path: Path, *extra: str) -> list[str]:
    return ["eval", "blue", "--split", "dev", "--private-manifest", str(private),
            "--out", str(out), "--model", "deepseek/deepseek-chat", "--max-spend-usd", "5",
            "--spend-ledger", str(tmp_path / "ledger.jsonl"), "--commit", "abc1234", *extra]


def _fake_case(case_id: str) -> SimpleNamespace:
    return SimpleNamespace(id=case_id, split="dev", source=f"cases/{case_id}/src")


def test_a_missing_private_manifest_is_refused(tmp_path: Path,
                                               capsys: pytest.CaptureFixture[str]) -> None:
    assert main(_args(tmp_path / "absent.yaml", tmp_path / "out", tmp_path)) == 2
    assert "private manifest not found" in capsys.readouterr().err


def test_private_run_records_must_go_outside_the_repository(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    private = tmp_path / "priv" / "manifest.yaml"
    private.parent.mkdir()
    private.write_text("cases: []\n", encoding="utf-8")
    assert main(_args(private, REPO_ROOT / "eval-out" / "private-oops", tmp_path)) == 2
    assert "outside the repository" in capsys.readouterr().err


def test_an_invalid_private_manifest_is_refused(tmp_path: Path,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    private = tmp_path / "priv" / "manifest.yaml"
    private.parent.mkdir()
    private.write_text("cases:\n- id: pc-0000\n", encoding="utf-8")
    assert main(_args(private, tmp_path / "out", tmp_path)) == 2
    assert "ABORTED" in capsys.readouterr().err


def test_the_run_is_rooted_at_the_private_manifest_directory(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from ares.eval.blue import container as container_mod
    from ares.eval.blue import oracles as oracles_mod
    from ares.eval.blue import run as run_mod
    from ares.eval.blue import sandbox as sandbox_mod

    private = tmp_path / "priv" / "manifest.yaml"
    private.parent.mkdir()
    private.write_text("cases: []\n", encoding="utf-8")
    seen: dict[str, Any] = {}

    def fake_manifest(path: Any, *, repo_root: Any, **_kw: Any) -> Any:
        seen["manifest"], seen["manifest_root"] = Path(path), Path(repo_root)
        return SimpleNamespace(cases=(_fake_case("pc-0001"), _fake_case("pc-0002")))

    class Backend:
        def __init__(self, runner: Any, work_root: Path, **kw: Any) -> None:
            seen["backend_root"] = kw.get("repo_root")
            self.runner = runner

        def start(self) -> None: ...

        def stop(self) -> None: ...

    class Executor:
        def __init__(self, runner: Any, cfg: Any, **_kw: Any) -> None:
            seen["executor_root"] = cfg.repo_root

    def fake_run_eval(cases: Any, cfg: Any, **kw: Any) -> dict[str, Path]:
        seen["cases"] = [c.id for c in cases]
        seen["out"] = kw["out_dir"]
        return {"runs": Path(kw["out_dir"]) / "runs.jsonl"}

    monkeypatch.setattr(blue_cases, "load_private_manifest", fake_manifest)
    monkeypatch.setattr(sandbox_mod, "available_runtime", lambda: "docker")
    monkeypatch.setattr(container_mod, "DockerSandboxBackend", Backend)
    monkeypatch.setattr(container_mod, "egress_check", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(container_mod, "sandbox_factory", lambda *a, **k: (lambda ws: None))
    monkeypatch.setattr(oracles_mod, "OracleExecutor", Executor)
    monkeypatch.setattr(run_mod, "run_eval", fake_run_eval)

    out = tmp_path / "out"
    assert main(_args(private, out, tmp_path, "--cases", "pc-0002")) == 0
    root = private.parent.resolve()
    assert seen["manifest_root"] == root
    assert seen["backend_root"] == root
    assert seen["executor_root"] == root
    assert seen["cases"] == ["pc-0002"]  # --cases still narrows a private run
    assert Path(seen["out"]) == out


def _patch_compose_seams(monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any], *,
                         is_compose: Callable[[Any], bool] | None = None) -> None:
    """Replace everything below the manifest loader so a COMPOSE selection runs with no
    container and no model: every seam records what it was handed in ``seen``. The
    ``is_compose`` hook decides per case (default: every case is a compose case)."""
    from ares.eval.blue import compose as compose_mod
    from ares.eval.blue import container as container_mod
    from ares.eval.blue import oracles as oracles_mod
    from ares.eval.blue import run as run_mod
    from ares.eval.blue import sandbox as sandbox_mod

    def fake_is_compose(case: Any, repo_root: Any = None) -> bool:
        seen.setdefault("detect_roots", []).append(Path(repo_root))
        return True if is_compose is None else is_compose(case)

    def fake_claim(repo_root: Any, work_root: Any) -> Any:
        seen["claim"] = (Path(repo_root), Path(work_root))
        return Path(work_root)

    class Backend:
        def __init__(self, runner: Any, work_root: Path, **_kw: Any) -> None:
            seen["compose_backend"] = True
            self.runner = runner

    class Executor:
        def __init__(self, backend: Any, cfg: Any = None) -> None:
            seen["route"] = "compose"
            seen["executor_root"] = cfg.repo_root

    class SingleContainerBackend:  # the single-container path must NOT be taken
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            seen["single_container"] = True

    class SingleContainerExecutor:  # nor its oracle executor
        def __init__(self, *_a: Any, **_kw: Any) -> None:
            seen["single_container"] = True

    def fake_run_eval(cases: Any, cfg: Any, **kw: Any) -> dict[str, Path]:
        seen["cases"] = [c.id for c in cases]
        return {"runs": Path(kw["out_dir"]) / "runs.jsonl"}

    monkeypatch.setattr(sandbox_mod, "available_runtime", lambda: "docker")
    monkeypatch.setattr(container_mod, "DockerSandboxBackend", SingleContainerBackend)
    monkeypatch.setattr(oracles_mod, "OracleExecutor", SingleContainerExecutor)
    monkeypatch.setattr(container_mod, "claim_work_root", fake_claim)
    monkeypatch.setattr(compose_mod, "is_compose_case", fake_is_compose)
    monkeypatch.setattr(compose_mod, "load_pins", lambda path: {})
    monkeypatch.setattr(compose_mod, "ComposeSandboxBackend", Backend)
    monkeypatch.setattr(compose_mod, "ComposeOracleExecutor", Executor)
    monkeypatch.setattr(compose_mod, "compose_sandbox_factory",
                        lambda *a, **k: (lambda ws: None))
    monkeypatch.setattr(compose_mod, "compose_egress_check", lambda *a, **k: (lambda: None))
    monkeypatch.setattr(run_mod, "run_eval", fake_run_eval)


def _patch_private_compose_run(monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any], *,
                               is_compose: Callable[[Any], bool] | None = None) -> None:
    """A PRIVATE manifest of two synthetic cases (``pc-0001``, ``pc-0002``) over the
    compose seams of :func:`_patch_compose_seams`."""

    def fake_manifest(path: Any, *, repo_root: Any, **_kw: Any) -> Any:
        seen["manifest_root"] = Path(repo_root)
        return SimpleNamespace(cases=(_fake_case("pc-0001"), _fake_case("pc-0002")))

    monkeypatch.setattr(blue_cases, "load_private_manifest", fake_manifest)
    _patch_compose_seams(monkeypatch, seen, is_compose=is_compose)


def test_a_private_compose_run_is_rooted_at_the_private_manifest_directory(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    private = tmp_path / "priv" / "manifest.yaml"
    private.parent.mkdir()
    private.write_text("cases: []\n", encoding="utf-8")
    seen: dict[str, Any] = {}
    _patch_private_compose_run(monkeypatch, seen)

    assert main(_args(private, tmp_path / "out", tmp_path, "--cases", "pc-0002")) == 0
    root = private.parent.resolve()
    assert seen["route"] == "compose"
    assert "single_container" not in seen
    # The regression guard: the compose executor resolves the case's compose tree under
    # ExecutorConfig.repo_root, so it must be the private directory, not this repository.
    assert seen["executor_root"] == root
    assert seen["executor_root"] != blue_cases.REPO_ROOT
    assert seen["detect_roots"] == [root]  # compose detection used the same root
    assert seen["claim"][0] == root  # the work-root guard is rooted the same way
    assert seen["cases"] == ["pc-0002"]
    assert "ABORTED" not in capsys.readouterr().err


def test_a_private_compose_selection_is_no_longer_refused(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    private = tmp_path / "priv" / "manifest.yaml"
    private.parent.mkdir()
    private.write_text("cases: []\n", encoding="utf-8")
    seen: dict[str, Any] = {}
    _patch_private_compose_run(monkeypatch, seen)

    # no --cases: the WHOLE private compose selection runs, with no refusal of the flag
    assert main(_args(private, tmp_path / "out", tmp_path)) == 0
    assert seen["cases"] == ["pc-0001", "pc-0002"]
    assert "--private-manifest" not in capsys.readouterr().err


def test_a_mixed_compose_and_single_container_private_selection_is_aborted(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    private = tmp_path / "priv" / "manifest.yaml"
    private.parent.mkdir()
    private.write_text("cases: []\n", encoding="utf-8")
    seen: dict[str, Any] = {}
    # pc-0001 is a compose case, pc-0002 is not: one invocation cannot run both kinds
    _patch_private_compose_run(monkeypatch, seen, is_compose=lambda case: case.id == "pc-0001")

    assert main(_args(private, tmp_path / "out", tmp_path)) == 2
    assert "mixes compose" in capsys.readouterr().err
    assert sorted(seen["detect_roots"]) == [private.parent.resolve()] * 2  # both were probed
    # aborted before any backend, executor, work-root claim or run was constructed
    for untouched in ("route", "executor_root", "compose_backend", "single_container",
                      "claim", "cases"):
        assert untouched not in seen


def test_a_public_compose_run_is_still_rooted_at_the_repository(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    """Guard: threading ``repo_root`` into the compose runner did not move a PUBLIC run
    (no ``--private-manifest``) off ``blue_cases.REPO_ROOT``."""
    manifest = tmp_path / "public.yaml"
    manifest.write_text("cases: []\n", encoding="utf-8")  # only has to exist; loader is faked
    seen: dict[str, Any] = {}

    def fake_public_manifest(path: Any, **_kw: Any) -> Any:
        seen["public_manifest"] = Path(path)
        return SimpleNamespace(cases=(_fake_case("bc-0001"),))

    def private_loader_must_not_run(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("a public run must not load a private manifest")

    _patch_compose_seams(monkeypatch, seen)
    monkeypatch.setattr(blue_cases, "load_manifest", fake_public_manifest)
    monkeypatch.setattr(blue_cases, "load_private_manifest", private_loader_must_not_run)

    assert main(["eval", "blue", "--split", "dev", "--manifest", str(manifest),
                 "--out", str(tmp_path / "out"),
                 "--model", "deepseek/deepseek-chat", "--max-spend-usd", "5",
                 "--spend-ledger", str(tmp_path / "ledger.jsonl"),
                 "--commit", "abc1234"]) == 0
    assert seen["public_manifest"] == manifest
    assert seen["route"] == "compose"
    assert "single_container" not in seen
    assert seen["executor_root"] == blue_cases.REPO_ROOT
    assert seen["claim"][0] == blue_cases.REPO_ROOT  # the work-root guard, same root
    assert seen["detect_roots"] == [blue_cases.REPO_ROOT]
    assert seen["cases"] == ["bc-0001"]
    assert "ABORTED" not in capsys.readouterr().err


def test_the_public_run_path_is_unchanged_without_the_flag(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "no-public.yaml"
    assert main(["eval", "blue", "--split", "dev", "--manifest", str(missing),
                 "--out", str(tmp_path / "out")]) == 2
    assert "Blue manifest not found" in capsys.readouterr().err
