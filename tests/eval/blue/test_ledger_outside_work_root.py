"""QA8-5: ``ares eval blue`` refuses a spend ledger that resolves inside the run's work
root (``<out>/work``), which sandboxed code can write."""

from __future__ import annotations

from pathlib import Path

import pytest

from ares.cli import _require_ledger_outside_work_root, main


def test_a_ledger_inside_the_work_root_is_refused(tmp_path: Path) -> None:
    work = tmp_path / "out" / "work"
    for inside in (work / "spend.jsonl", work / "deep" / "er" / "spend.jsonl", work):
        with pytest.raises(ValueError, match="inside the run's work root"):
            _require_ledger_outside_work_root(inside, work)


def test_a_ledger_outside_the_work_root_is_fine(tmp_path: Path) -> None:
    work = tmp_path / "out" / "work"
    _require_ledger_outside_work_root(tmp_path / "out" / "spend.jsonl", work)
    _require_ledger_outside_work_root(tmp_path / "out" / "work-notes" / "s.jsonl", work)
    _require_ledger_outside_work_root(tmp_path / "elsewhere" / "spend.jsonl", work)


def test_a_symlink_into_the_work_root_is_resolved_and_refused(tmp_path: Path) -> None:
    work = tmp_path / "out" / "work"
    work.mkdir(parents=True)
    link = tmp_path / "link.jsonl"
    link.symlink_to(work / "spend.jsonl")
    with pytest.raises(ValueError, match="inside the run's work root"):
        _require_ledger_outside_work_root(link, work)
    # ... and a `..` path that lands inside it
    with pytest.raises(ValueError):
        _require_ledger_outside_work_root(tmp_path / "out" / "x" / ".." / "work" / "s.jsonl",
                                          work)


@pytest.mark.parametrize("via", ["flag", "env"])
def test_the_eval_command_aborts_before_any_run(
        tmp_path: Path, via: str, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "out"
    ledger = out / "work" / "spend.jsonl"
    monkeypatch.delenv("ARES_SPEND_LEDGER", raising=False)
    args = ["eval", "blue", "--split", "dev", "--out", str(out)]
    if via == "flag":
        args += ["--spend-ledger", str(ledger)]
    else:
        monkeypatch.setenv("ARES_SPEND_LEDGER", str(ledger))
    assert main(args) == 2
    err = capsys.readouterr().err
    assert "ABORTED" in err and "inside the run's work root" in err
    assert not ledger.exists()
