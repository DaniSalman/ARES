"""QA round 5 (M3-fix N1-N20, QA4-1..6): adversarial checks of the fixed behaviours.

Spend-cap hard stop (incl. concurrent invocations sharing the global ledger),
ledger integrity, spend of an attempt that raises, Verify revert never following
symlinks/hard links out of the workspace, chmod-000 handling, and the oracle
container's asset mounts.

No model, no network, no container: fake arms/executors and fake price files only.
Tests marked ``xfail(strict=True, reason="QA5-<n>")`` demonstrate a reported bug.
"""

from __future__ import annotations

import json
import math
import os
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from ares.blue.arms.phased import code_changes, restore
from ares.eval.blue import run as run_mod
from ares.eval.blue import safefs
from ares.eval.blue.cases import BlueCase
from ares.eval.blue.container import UnsafeAssetError, checked_assets
from ares.eval.blue.oracles import Execution
from ares.eval.blue.protocol import (
    Budget,
    OracleOutcomes,
    RemediationResult,
    RemediationTask,
    Usage,
)
from ares.eval.blue.run import RunConfig, run_eval
from ares.eval.blue.sandbox import EgressSelfTest
from ares.eval.blue.workspace import copy_tree

ROOT_USER = hasattr(os, "geteuid") and os.geteuid() == 0


# --------------------------------------------------------------------------- #
# fakes (no model, no container)
# --------------------------------------------------------------------------- #


@dataclass
class _Cfg:
    work_root: Path
    repo_root: Path


class FakeExecutor:
    def __init__(self, root: Path) -> None:
        self.cfg = _Cfg(root, root)

    def prepare(self, case: Any) -> None:
        pass

    def workspace(self, case: Any, dest: Path) -> Path:
        dest.mkdir(parents=True)
        (dest / "app.py").write_text("x\n")
        return dest

    def execute(self, case: Any, result: RemediationResult, *, provenance: str) -> Execution:
        return Execution(case_id=case.id, status="scored",
                         outcomes=OracleOutcomes(patch_produced=False, patch_applies=False))


class Spender:
    """Every attempt really costs $0.20 (50k output tokens at $4/M); worst case $0.40."""

    name = "ares-blue-stub"

    def __init__(self, hook: Any = None) -> None:
        self.n = 0
        self.hook = hook

    def remediate(self, task: RemediationTask) -> RemediationResult:
        self.n += 1
        if self.hook is not None:
            self.hook(self.n)
        return RemediationResult(diff="", usage=Usage(tokens_out=50_000), stopped_by="submit")


@pytest.fixture
def prices(tmp_path: Path) -> Path:
    p = tmp_path / "prices.yaml"
    p.write_text("models:\n  fake/priced:\n    input_per_mtok: 1.0\n"
                 "    cached_per_mtok: 0.1\n    output_per_mtok: 4.0\n"
                 "    retrieved: '2026-11-24'\n")
    return p


def _cfg(prices: Path, ledger: Path, cap: float | None = 0.85) -> RunConfig:
    return RunConfig(arms=("ares-blue-stub",), budget=Budget(
        max_tokens=100_000, max_tool_calls=10, max_wall_s=60), commit="c", repetitions=1,
        model_name="fake/priced", max_spend_usd=cap, prices_file=prices, spend_ledger=ledger)


def _go(tmp: Path, out: str, cfg: RunConfig, cases: Sequence[BlueCase]) -> None:
    run_eval(cases, cfg, executor=FakeExecutor(tmp),  # type: ignore[arg-type]
             egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp / out)


def _ledger_total(ledger: Path) -> float:
    return sum(json.loads(ln)["cost_usd"] for ln in ledger.read_text().splitlines()
               if ln.strip())


def _patch(monkeypatch: pytest.MonkeyPatch, arms: dict[str, Spender]) -> None:
    """``get_arm`` hands out the arm registered for the current invocation."""
    monkeypatch.setattr(run_mod, "get_arm", lambda _n, _c: arms["current"])
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cs: (list(cs), {}))


# --------------------------------------------------------------------------- #
# spend cap: hard stop and the global ledger
# --------------------------------------------------------------------------- #


def test_sequential_invocations_never_exceed_the_cap(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Control: five back-to-back invocations, different --out dirs, one ledger."""
    ledger = tmp_path / "g.jsonl"
    arms: dict[str, Spender] = {}
    _patch(monkeypatch, arms)
    for i in range(5):
        arms["current"] = Spender()
        _go(tmp_path, f"out{i}", _cfg(prices, ledger), [make_case(f"c{i}{j}") for j in range(4)])
    assert _ledger_total(ledger) <= 0.85 + 1e-9


def test_two_concurrent_invocations_cannot_jointly_exceed_the_cap(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invocation A starts (ledger empty); while its first attempt runs, invocation B
    (another --out, same global ledger) runs to the cap. A then continues against
    its stale baseline. Deterministic stand-in for two processes started together."""
    ledger = tmp_path / "g.jsonl"
    arms: dict[str, Spender] = {}
    _patch(monkeypatch, arms)

    def start_b(n: int) -> None:
        if n == 1:
            arms["current"] = Spender()
            _go(tmp_path, "b", _cfg(prices, ledger), [make_case(f"b{j}") for j in range(4)])
            arms["current"] = a

    a = Spender(hook=start_b)
    arms["current"] = a
    _go(tmp_path, "a", _cfg(prices, ledger), [make_case(f"a{j}") for j in range(4)])
    # B spends $0.60, A another $0.60: $1.20 against a $0.85 "hard" cap.
    assert _ledger_total(ledger) <= 0.85 + 1e-9


def test_threaded_invocations_cannot_jointly_exceed_the_cap(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fixed by QA5-1 (worst-case reservations under a file lock). The original
    barrier waited for all three invocations to be inside their first attempt at
    once, i.e. three $0.40 reservations against a $0.85 cap, which the fix correctly
    refuses; each attempt now overlaps the others by sleeping instead."""
    import time

    ledger = tmp_path / "g.jsonl"
    monkeypatch.setattr(run_mod, "validate_cases", lambda _ex, cs: (list(cs), {}))

    # QA6: the sleep alone does not prove the attempts overlapped; record the peak
    # number of attempts in flight and the ledger (reservations included) seen
    # from inside every attempt.
    gate = threading.Lock()
    inflight = [0, 0]  # current, peak
    seen: list[float] = []

    class Slow(Spender):
        def remediate(self, task: RemediationTask) -> RemediationResult:
            with gate:
                inflight[0] += 1
                inflight[1] = max(inflight)
            seen.append(_ledger_total(ledger))
            time.sleep(0.2)  # attempts of the three threads overlap
            with gate:
                inflight[0] -= 1
            return super().remediate(task)

    by_thread: dict[int, Spender] = {}
    monkeypatch.setattr(run_mod, "get_arm",
                        lambda _n, _c: by_thread.setdefault(threading.get_ident(), Slow()))
    errors: list[BaseException] = []

    def go(i: int) -> None:
        try:
            _go(tmp_path, f"t{i}", _cfg(prices, ledger), [make_case(f"t{i}{j}") for j in range(4)])
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors
    assert inflight[1] == 2  # two $0.40 reservations fit under $0.85, never three
    assert seen and max(seen) <= 0.85 + 1e-9  # pending reservations included
    assert _ledger_total(ledger) <= 0.85 + 1e-9


def test_a_nan_ledger_entry_does_not_disable_the_cap(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = tmp_path / "g.jsonl"
    ledger.write_text('{"run_id": "x", "attempt": 1, "cost_usd": NaN, "out": "/o"}\n')
    arm = Spender()
    _patch(monkeypatch, {"current": arm})
    try:
        _go(tmp_path, "out", _cfg(prices, ledger), [make_case(f"c{j}") for j in range(10)])
    except Exception:  # noqa: BLE001, S110 - refusing to start is acceptable
        pass
    assert arm.n <= 2  # a valid ledger allows at most 2 attempts at $0.85


def test_a_negative_ledger_entry_does_not_raise_the_cap(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = tmp_path / "g.jsonl"
    ledger.write_text('{"run_id": "x", "attempt": 1, "cost_usd": -100, "out": "/o"}\n')
    arm = Spender()
    _patch(monkeypatch, {"current": arm})
    try:
        _go(tmp_path, "out", _cfg(prices, ledger), [make_case(f"c{j}") for j in range(10)])
    except Exception:  # noqa: BLE001, S110
        pass
    assert arm.n <= 3


def test_a_truncated_ledger_line_fails_closed(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A torn last line (a crash mid-append) must not reset or ignore spend: the run
    refuses before any attempt."""
    ledger = tmp_path / "g.jsonl"
    ledger.write_text('{"run_id": "x", "attempt": 1, "cost_usd": 0.8, "out": "/o"}\n'
                      '{"run_id": "y", "attempt": 1, "cost_')
    arm = Spender()
    _patch(monkeypatch, {"current": arm})
    with pytest.raises(ValueError):
        _go(tmp_path, "out", _cfg(prices, ledger), [make_case("c1")])
    assert arm.n == 0


def test_the_cap_is_checked_before_every_retry(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Infra failures retry; each retry is a paid attempt and must pass the cap check."""
    ledger = tmp_path / "g.jsonl"

    class Flaky(Spender):
        def remediate(self, task: RemediationTask) -> RemediationResult:
            self.n += 1
            return RemediationResult(diff="", usage=Usage(tokens_out=50_000),
                                     stopped_by="error", error_kind="infra",
                                     stop_reason="rate limited")

    arm = Flaky()
    _patch(monkeypatch, {"current": arm})
    run_eval([make_case("c1")], _cfg(prices, ledger, cap=0.75),
             executor=FakeExecutor(tmp_path),  # type: ignore[arg-type]
             egress_check=lambda: EgressSelfTest(True, "ok"), out_dir=tmp_path / "out",
             sleep=lambda _s: None)
    # 0 + 0.4 and 0.2 + 0.4 pass; 0.4 + 0.4 > 0.75 stops before the third attempt
    assert arm.n == 2 and _ledger_total(ledger) == pytest.approx(0.40)
    summary = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert "spend cap" in summary["stopped"]


def test_an_attempt_that_raises_is_still_charged_to_the_ledger(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger = tmp_path / "g.jsonl"

    def boom(n: int) -> None:
        if n == 2:  # e.g. an arm bug after its model calls, or Ctrl-C mid-attempt
            raise KeyboardInterrupt

    arm = Spender(hook=boom)
    _patch(monkeypatch, {"current": arm})
    with pytest.raises(KeyboardInterrupt):
        _go(tmp_path, "out", _cfg(prices, ledger, cap=10.0),
            [make_case("c1"), make_case("c2")])
    # attempt 1 is ledgered; attempt 2 was started (and possibly paid): charged too
    assert len(ledger.read_text().splitlines()) == 2


def test_a_failing_charge_does_not_mask_the_attempts_exception(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """QA6 nit (run.py): if recording charged_on_error itself fails, the attempt's own
    exception still surfaces (with a note) and the line stays reserved (charged)."""
    from ares.eval.blue import spend

    ledger = tmp_path / "g.jsonl"
    real_settle = spend.settle

    def settle(path: Path, rid: str, *, cost: float | None, stopped_by: str | None) -> float:
        if cost is None:
            raise OSError("disk full")
        return real_settle(path, rid, cost=cost, stopped_by=stopped_by)

    def boom(n: int) -> None:
        raise RuntimeError("the arm's own failure")

    monkeypatch.setattr(spend, "settle", settle)
    _patch(monkeypatch, {"current": Spender(hook=boom)})
    with pytest.raises(RuntimeError, match="the arm's own failure") as info:
        _go(tmp_path, "out", _cfg(prices, ledger, cap=10.0), [make_case("c1")])
    assert any("stays reserved" in n for n in getattr(info.value, "__notes__", []))
    (entry,) = spend.read_entries(ledger)
    assert entry["status"] == spend.RESERVED and entry["cost_usd"] == pytest.approx(0.4)


def test_a_crash_keeps_the_ledger_and_the_scored_run(
    tmp_path: Path, prices: Path, make_case: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Record-on-exception (N10): the completed attempt's run and ledger line survive,
    the report is written, and a resume does not re-run (or re-pay) the scored run."""
    ledger = tmp_path / "g.jsonl"

    def boom(n: int) -> None:
        if n == 2:
            raise RuntimeError("arm bug")

    arms = {"current": Spender(hook=boom)}
    _patch(monkeypatch, arms)
    with pytest.raises(RuntimeError):
        _go(tmp_path, "out", _cfg(prices, ledger, cap=10.0),
            [make_case("c1"), make_case("c2")])
    assert len((tmp_path / "out" / "runs.jsonl").read_text().splitlines()) == 1
    assert (tmp_path / "out" / "summary.json").is_file()
    # QA5-3 (decided 2026-11-26): the attempt that raised stays charged at its
    # reserved worst case ($0.40), on top of the scored attempt's $0.20.
    assert _ledger_total(ledger) == pytest.approx(0.60)
    arms["current"] = Spender()
    _go(tmp_path, "out", _cfg(prices, ledger, cap=10.0), [make_case("c1"), make_case("c2")])
    assert arms["current"].n == 1  # only c2 re-runs
    assert len((tmp_path / "out" / "runs.jsonl").read_text().splitlines()) == 2


# --------------------------------------------------------------------------- #
# N1 / QA4-1: Verify revert never follows links out of the workspace
# --------------------------------------------------------------------------- #


def _ws(tmp: Path) -> tuple[Path, Path, Path]:
    ws = tmp / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "app.js").write_text("orig\n")
    (ws / "lib.js").write_text("lib\n")
    base = copy_tree(ws, tmp / "base")
    outside = tmp / "outside"
    outside.mkdir()
    (outside / "app.js").write_text("HOST\n")
    (outside / "secret.env").write_text("KEY=1\n")
    return ws, base, outside


def test_revert_replaces_a_leaf_symlink_without_writing_through(tmp_path: Path) -> None:
    ws, base, outside = _ws(tmp_path)
    (ws / "lib.js").unlink()
    (ws / "lib.js").symlink_to(outside / "secret.env")  # absolute host path
    changed = code_changes(base, ws)
    assert "lib.js" in changed
    assert restore(base, ws, changed) == []
    assert (outside / "secret.env").read_text() == "KEY=1\n"
    assert not (ws / "lib.js").is_symlink() and (ws / "lib.js").read_text() == "lib\n"


def test_revert_never_writes_through_a_symlinked_parent_directory(tmp_path: Path) -> None:
    ws, base, outside = _ws(tmp_path)
    import shutil

    shutil.rmtree(ws / "src")
    (ws / "src").symlink_to(outside)  # src/app.js now resolves to outside/app.js
    changed = code_changes(base, ws)
    assert "src/app.js" in changed
    failed = restore(base, ws, changed)
    assert (outside / "app.js").read_text() == "HOST\n"
    assert failed == ["src/app.js"]  # refused (reported), never written through
    assert sorted(p.name for p in outside.iterdir()) == ["app.js", "secret.env"]


def test_revert_of_a_leaf_turned_directory_does_not_follow_links_inside_it(
    tmp_path: Path,
) -> None:
    ws, base, outside = _ws(tmp_path)
    (ws / "lib.js").unlink()
    (ws / "lib.js").mkdir()
    (ws / "lib.js" / "x").symlink_to(outside, target_is_directory=True)
    assert restore(base, ws, code_changes(base, ws)) == []
    assert (ws / "lib.js").read_text() == "lib\n"
    assert sorted(p.name for p in outside.iterdir()) == ["app.js", "secret.env"]


def test_revert_never_writes_through_a_hard_link(tmp_path: Path) -> None:
    ws, base, outside = _ws(tmp_path)
    (ws / "lib.js").unlink()
    os.link(outside / "secret.env", ws / "lib.js")  # same inode as the host file
    (ws / "lib.js").chmod(0o644)
    assert restore(base, ws, code_changes(base, ws)) == []
    assert (outside / "secret.env").read_text() == "KEY=1\n"
    assert (ws / "lib.js").read_text() == "lib\n"


def test_revert_replaces_a_fifo_without_hanging(tmp_path: Path) -> None:
    ws, base, _ = _ws(tmp_path)
    (ws / "lib.js").unlink()
    os.mkfifo(ws / "lib.js")
    assert safefs.read_bytes(ws, "lib.js") is None  # O_NONBLOCK: no hang
    assert restore(base, ws, code_changes(base, ws)) == []
    assert (ws / "lib.js").read_text() == "lib\n"


@pytest.mark.parametrize("rel", ["../outside/app.js", "/etc/passwd", "src/../../x", ""])
def test_safefs_refuses_paths_leaving_the_tree(tmp_path: Path, rel: str) -> None:
    ws, _, outside = _ws(tmp_path)
    with pytest.raises(safefs.UnsafePathError):
        safefs.write_bytes(ws, rel, b"pwned")
    assert (outside / "app.js").read_text() == "HOST\n"


@pytest.mark.skipif(ROOT_USER or sys.platform == "win32", reason="needs a non-root POSIX user")
def test_chmod_000_file_in_verify_is_detected_and_reverted(tmp_path: Path) -> None:
    ws, base, _ = _ws(tmp_path)
    (ws / "lib.js").chmod(0)
    changed = code_changes(base, ws)
    assert "lib.js" in changed
    assert restore(base, ws, changed) == []
    assert (ws / "lib.js").read_text() == "lib\n"


@pytest.mark.skipif(ROOT_USER or sys.platform == "win32", reason="needs a non-root POSIX user")
def test_chmod_000_directory_in_verify_is_not_fatal(tmp_path: Path) -> None:
    """A code directory made unreadable: the diff and revert must not crash; the
    file is either reverted or reported as not revertable."""
    ws, base, _ = _ws(tmp_path)
    (ws / "src").chmod(0)
    try:
        changed = code_changes(base, ws)
        failed = restore(base, ws, changed)
        assert "src/app.js" in changed
        assert "src/app.js" in failed or (ws / "src" / "app.js").read_text() == "orig\n"
    finally:
        (ws / "src").chmod(0o755)


# --------------------------------------------------------------------------- #
# N9: the oracle container may not see the repository (.env, fixed/)
# --------------------------------------------------------------------------- #


def _repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    (repo / "labs" / "c1" / "fixed").mkdir(parents=True)
    (repo / "labs" / "c1" / "poc.sh").write_text("#!/bin/sh\n")
    (repo / "labs" / "c1" / "fixed" / "app.py").write_text("x\n")
    (repo / ".env").write_text("SECRET=1\n")
    return repo


@pytest.mark.parametrize("asset", [".env", "labs/c1/fixed/app.py", "labs", "."])
def test_oracle_assets_refuse_secrets_fixes_and_directories(tmp_path: Path, asset: str) -> None:
    repo = _repo(tmp_path)
    with pytest.raises(UnsafeAssetError):
        checked_assets([repo / asset], repo, tmp_path / "work")


def test_oracle_assets_refuse_a_symlink_to_the_env_file(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "labs" / "c1" / "poc_link.sh").symlink_to(repo / ".env")
    with pytest.raises(UnsafeAssetError):
        checked_assets([repo / "labs" / "c1" / "poc_link.sh"], repo, tmp_path / "work")


def test_a_work_root_containing_the_repo_is_refused(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    work_root = tmp_path  # e.g. --out ~ with the repo at ~/work/ARES -> ~/work
    with pytest.raises(UnsafeAssetError):
        checked_assets([repo / ".env", repo / "labs" / "c1" / "poc.sh"], repo, work_root)


def test_nan_is_not_a_valid_cost() -> None:
    """Documents why QA5-2 matters: NaN compares False against everything."""
    nan = float("nan")
    assert not (nan + 0.4 > 0.85) and math.isnan(nan)
