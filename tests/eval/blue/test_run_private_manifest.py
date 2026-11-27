"""``ares eval blue --private-manifest`` on the RUN path (pre-freeze fix B1).

A private-only run: the held-out cases' files live outside this repository, so the
oracle executor and the sandbox backend are rooted at the private manifest's
directory, and the run's records must be written outside the repository too. No
model call, no container: the backend, executor and ``run_eval`` are replaced by
recorders, and only synthetic data is used (never a real private case).
"""

from __future__ import annotations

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


def test_the_public_run_path_is_unchanged_without_the_flag(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "no-public.yaml"
    assert main(["eval", "blue", "--split", "dev", "--manifest", str(missing),
                 "--out", str(tmp_path / "out")]) == 2
    assert "Blue manifest not found" in capsys.readouterr().err
