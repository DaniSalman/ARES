"""QA round 7 (final): do the QA6 fixes close their findings? Adversarial checks of the
spend-cap requirement, ``ares eval spend pending|reconcile``, ``ares --env-file``, the
work-root marker and the committed dev-screen results.

No model, no network, no Docker. Bugs are ``xfail(strict=True, reason="QA7-<n>")``.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from ares.cli import _require_spend_cap, load_env_file, main
from ares.eval.blue import spend
from ares.eval.blue.cases import REPO_ROOT
from ares.eval.blue.container import (
    WORK_ROOT_MARKER,
    UnsafeAssetError,
    check_work_root,
    claim_work_root,
)
from ares.eval.blue.protocol import Budget

BUDGET = Budget(max_tokens=1_000_000, max_tool_calls=60, max_wall_s=900)


# --------------------------------------------------------------------------- #
# QA6-M2: a run that can cost money must have a cap
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("model", ["deepseek/deepseek-chat", "deepseek-chat"])
def test_the_screen_model_and_its_alias_need_a_cap(model: str) -> None:
    with pytest.raises(ValueError, match="no spend cap"):
        _require_spend_cap(model, BUDGET, None)
    _require_spend_cap(model, BUDGET, 1.0)  # with a cap: fine


# QA7-1 (fixed): an unpriced model name that still bills is refused.
@pytest.mark.parametrize("model", [
    "openai/deepseek-chat",           # OpenAI-compatible route to the same paid API
    "deepseek/deepseek-chat-v9",      # a model id newer than the pinned price map
    "openrouter/deepseek/deepseek-chat",
])
def test_an_unpriced_paid_model_cannot_run_without_a_cap(model: str) -> None:
    with pytest.raises(ValueError):
        _require_spend_cap(model, BUDGET, None)


# --------------------------------------------------------------------------- #
# ares eval spend pending | reconcile
# --------------------------------------------------------------------------- #


def _dead_pid() -> int:
    """The pid of a process that has exited (and been reaped)."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _orphan(ledger: Path, rid: str) -> None:
    """Make reservation ``rid`` look like it was made by a process that has since died
    (spend.reserve records the pytest process's own, live pid)."""
    entries = spend.read_entries(ledger)
    for e in entries:
        if e["reservation"] == rid:
            e["pid"] = _dead_pid()
    spend._rewrite(ledger, entries)


def _reserve(ledger: Path, run_id: str = "r", *, orphan: bool = True) -> str:
    rid = spend.reserve(ledger, worst=0.4, cap=None, out="/o", run_id=run_id, attempt=1,
                        price_source="t")
    assert rid is not None
    if orphan:
        _orphan(ledger, rid)
    return rid


def _cli(ledger: Path, *args: str) -> int:
    return main(["eval", "spend", "--spend-ledger", str(ledger), *args])


def test_a_late_settle_after_reconcile_refuses_and_is_visible(tmp_path: Path) -> None:
    """Documented race: reconciling an attempt that is still running. The late settle
    must refuse loudly (never silently double-write or drop the line)."""
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger, orphan=False)  # its pid (this process) is alive
    assert _cli(ledger, "reconcile", rid, "--cost", "0.01", "--note", "qa") == 2  # QA8-4
    assert _cli(ledger, "reconcile", rid, "--cost", "0.01", "--note", "qa", "--force") == 0
    with pytest.raises(spend.LedgerError, match="not pending"):
        spend.settle(ledger, rid, cost=0.30, stopped_by="submit")
    entries = spend.read_entries(ledger)
    assert len(entries) == 1 and entries[0]["status"] == spend.RECONCILED
    assert spend.spend_so_far(ledger) == pytest.approx(0.01)


@pytest.mark.parametrize("cost", ["nan", "inf", "-0.01", "-inf", "1e999"])
def test_reconcile_cli_refuses_invalid_costs_and_leaves_the_line(
        tmp_path: Path, cost: str, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _reserve(ledger)
    assert _cli(ledger, "reconcile", rid, f"--cost={cost}") == 2
    assert "refused" in capsys.readouterr().err
    assert spend.read_entries(ledger)[0]["status"] == spend.RESERVED


def test_reconcile_cli_unknown_id_twice_and_settled(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    a, b = _reserve(ledger, "a"), _reserve(ledger, "b")
    spend.settle(ledger, b, cost=0.1, stopped_by="submit")
    assert _cli(ledger, "reconcile", "deadbeef", "--cost", "0") == 2
    assert _cli(ledger, "reconcile", b, "--cost", "0") == 2  # settled: not pending
    assert _cli(ledger, "reconcile", a, "--cost", "0.02") == 0
    assert _cli(ledger, "reconcile", a, "--cost", "0") == 2  # twice: refused
    assert spend.spend_so_far(ledger) == pytest.approx(0.12)


def test_pending_lists_only_reserved_lines_and_refuses_a_bad_ledger(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = tmp_path / "g.jsonl"
    a = _reserve(ledger, "a")
    spend.settle(ledger, _reserve(ledger, "b"), cost=0.1, stopped_by="submit")
    assert _cli(ledger, "pending") == 0
    out = json.loads(capsys.readouterr().out)
    assert [p["reservation"] for p in out["pending"]] == [a]
    ledger.write_text(ledger.read_text() + '{"cost_usd": NaN}\n')
    assert _cli(ledger, "pending") == 2


def test_reconcile_through_a_symlinked_ledger_keeps_the_link(tmp_path: Path) -> None:
    real = tmp_path / "real" / "spend.jsonl"
    real.parent.mkdir()
    link = tmp_path / "link.jsonl"
    rid = _reserve(real)
    link.symlink_to(real)
    assert _cli(link, "reconcile", rid, "--cost", "0.05") == 0
    assert link.is_symlink() and spend.spend_so_far(real) == pytest.approx(0.05)


# --------------------------------------------------------------------------- #
# ares --env-file: parsed, never executed, values never printed
# --------------------------------------------------------------------------- #


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for k in [k for k in os.environ if k.startswith("QA7_")]:
        monkeypatch.delenv(k)
    return monkeypatch


def test_env_file_edge_cases(tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    marker = tmp_path / "pwned"
    env = tmp_path / ".env"
    env.write_bytes((
        "# leading comment\r\n"
        "   \r\n"
        "QA7_CRLF=crlf-value\r\n"
        "export   QA7_EXPORT=x\r\n"
        "QA7_EQ=a=b==c\r\n"
        "QA7_DQ=\"two words\"\r\n"
        "QA7_SQ='single $HOME'\r\n"
        "QA7_MIX=\"mismatched'\r\n"
        "QA7_EMPTY=\r\n"
        "QA7_SPACES =  padded  \r\n"
        f"QA7_BT=`touch {marker}`\r\n"
        f"QA7_SUB=$(touch {marker})\r\n"
        "QA7_VAR=${HOME}\r\n"
        "  # indented comment\r\n"
    ).encode())
    keys = load_env_file(env)
    assert not marker.exists()  # nothing executed
    e = os.environ
    assert e["QA7_CRLF"] == "crlf-value"  # no trailing \r
    assert e["QA7_EXPORT"] == "x"
    assert e["QA7_EQ"] == "a=b==c"
    assert e["QA7_DQ"] == "two words"
    assert e["QA7_SQ"] == "single $HOME"  # never expanded
    assert e["QA7_MIX"] == "\"mismatched'"
    assert e["QA7_EMPTY"] == ""
    assert e["QA7_SPACES"] == "padded"
    assert e["QA7_BT"] == f"`touch {marker}`" and e["QA7_SUB"] == f"$(touch {marker})"
    assert e["QA7_VAR"] == "${HOME}"
    assert len(keys) == 11


@pytest.mark.parametrize("line", [
    "sk-live-SECRET-VALUE-0123456789",           # a pasted key, no '='
    "QA7 BAD=SECRET-VALUE-0123456789",           # space in the key
    "1QA7=SECRET-VALUE-0123456789",              # key starts with a digit
    "export",                                     # bare export
    "=SECRET-VALUE-0123456789",                  # no key
])
def test_malformed_lines_refuse_without_printing_the_value(
        tmp_path: Path, line: str, clean_env: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    env = tmp_path / ".env"
    env.write_text(f"QA7_OK=1\n{line}\n")
    assert main(["--env-file", str(env), "scope-check", "127.0.0.1"]) == 2
    cap = capsys.readouterr()
    assert "SECRET-VALUE" not in cap.err + cap.out


def test_a_non_utf8_env_file_refuses_without_printing_bytes(
        tmp_path: Path, clean_env: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    env = tmp_path / ".env"
    env.write_bytes(b"QA7_K=SECRET-VALUE-\xff\xfe-0123\n")
    assert main(["--env-file", str(env), "scope-check", "127.0.0.1"]) == 2
    cap = capsys.readouterr()
    assert "SECRET-VALUE" not in cap.err + cap.out


def test_a_missing_env_file_refuses(tmp_path: Path) -> None:
    assert main(["--env-file", str(tmp_path / "absent"), "scope-check", "127.0.0.1"]) == 2


# QA7-2 (fixed): an inline comment after an unquoted value is dropped.
def test_inline_comment_after_an_unquoted_value_is_stripped(
        tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    env = tmp_path / ".env"
    env.write_text("QA7_CAP=1.70  # the pre-registered cap\n")
    load_env_file(env)
    assert os.environ["QA7_CAP"] == "1.70"


# QA7-3 (fixed): a UTF-8 BOM is tolerated.
def test_a_bom_prefixed_env_file_loads(tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    env = tmp_path / ".env"
    env.write_bytes("﻿QA7_BOM=1\n".encode())
    load_env_file(env)
    assert os.environ["QA7_BOM"] == "1"


def test_quoted_values_keep_hashes_and_drop_a_trailing_comment(
        tmp_path: Path, clean_env: pytest.MonkeyPatch) -> None:
    env = tmp_path / ".env"
    env.write_text(
        'QA7_Q1="a # b"\n'
        "QA7_Q2='a #b'  # trailing\n"
        'QA7_Q3="x"\t# tab comment\n'
        "QA7_HASH=abc#def\n"        # no whitespace before '#': part of the value
        "QA7_ONLYC=   # nothing\n"
        "QA7_LEAD=#notcomment\n"
    )
    load_env_file(env)
    e = os.environ
    assert e["QA7_Q1"] == "a # b" and e["QA7_Q2"] == "a #b" and e["QA7_Q3"] == "x"
    assert e["QA7_HASH"] == "abc#def" and e["QA7_ONLYC"] == "" and e["QA7_LEAD"] == "#notcomment"


def test_a_malformed_line_partway_through_sets_nothing(
        tmp_path: Path, clean_env: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    """QA7-3: parse and validate the whole file first; no variable is set on a failure."""
    env = tmp_path / ".env"
    env.write_bytes("\ufeffQA7_FIRST=1\nQA7_SECOND=2\nsk-SECRET-VALUE-0123456789\nQA7_LAST=3\n"
                    .encode())
    assert main(["--env-file", str(env), "scope-check", "127.0.0.1"]) == 2
    assert not any(k in os.environ for k in ("QA7_FIRST", "QA7_SECOND", "QA7_LAST"))
    cap = capsys.readouterr()
    assert "SECRET-VALUE" not in cap.err + cap.out


# --------------------------------------------------------------------------- #
# QA6-3: the work-root marker
# --------------------------------------------------------------------------- #


def _repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    repo.mkdir()
    (repo / ".env").write_text("K=1\n")
    return repo


def test_a_non_empty_unmarked_directory_is_refused(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    home_work = tmp_path / "home" / "work"
    home_work.mkdir(parents=True)
    (home_work / "notes.txt").write_text("private\n")
    with pytest.raises(UnsafeAssetError, match="did not create"):
        claim_work_root(repo, home_work)


@pytest.mark.parametrize("kind", ["dir", "symlink", "dangling"])
def test_a_marker_that_is_not_a_regular_file_does_not_approve(tmp_path: Path,
                                                               kind: str) -> None:
    repo = _repo(tmp_path)
    wr = tmp_path / "w"
    wr.mkdir()
    (wr / "user.txt").write_text("x\n")
    m = wr / WORK_ROOT_MARKER
    if kind == "dir":
        m.mkdir()
    elif kind == "symlink":
        (tmp_path / "elsewhere").mkdir()
        m.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    else:
        m.symlink_to(tmp_path / "nope")
    with pytest.raises(UnsafeAssetError):
        check_work_root(repo, wr)


def test_a_marker_planted_below_the_work_root_never_approves_its_parent(
        tmp_path: Path) -> None:
    """Container code can write only inside the work root. A marker it plants in a
    subdirectory approves only that subdirectory, which is ARES-owned already."""
    repo = _repo(tmp_path)
    parent = tmp_path / "home"
    wr = parent / "work"
    claim_work_root(repo, wr)
    (parent / "private.txt").write_text("x\n")
    (wr / "sub").mkdir()
    (wr / "sub" / WORK_ROOT_MARKER).write_text("forged\n")
    with pytest.raises(UnsafeAssetError):
        check_work_root(repo, parent)  # the parent (user data) is still refused


def test_a_work_root_reached_through_a_symlink_is_checked_at_its_target(
        tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (tmp_path / "link").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(UnsafeAssetError):
        check_work_root(repo, tmp_path / "link")  # resolves to a parent of the repo


# --------------------------------------------------------------------------- #
# results/blue/dev-screen: committed records are clean and match the justification
# --------------------------------------------------------------------------- #

RESULTS = REPO_ROOT / "results" / "blue" / "dev-screen"
_SECRETISH = re.compile(r"/Users/|/home/[a-z]|\\Users\\|sk-[A-Za-z0-9]{20,}|"
                        r"Bearer\s+[A-Za-z0-9._-]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*KEY|"
                        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.(com|edu|org|net)\b")


def test_committed_screen_results_carry_no_secrets_or_host_paths() -> None:
    files = sorted(p for p in RESULTS.rglob("*") if p.is_file())
    assert files
    for p in files:
        text = p.read_text(encoding="utf-8")
        hit = _SECRETISH.search(text)
        assert hit is None, f"{p.relative_to(REPO_ROOT)}: {hit.group(0)[:12]}..."


def test_committed_screen_results_match_the_justification() -> None:
    just: dict[str, Any] = json.loads(
        (REPO_ROOT / "configs" / "blue" / "champion-justification.json").read_text())
    for inp in just["inputs"]:
        p = REPO_ROOT / inp["path"]
        assert hashlib.sha256(p.read_bytes()).hexdigest() == inp["sha256"]
        assert sum(1 for ln in p.read_text().splitlines() if ln.strip()) == inp["n_records"]
    ledger = spend.read_entries(RESULTS / "spend-ledger.jsonl")  # validates every line
    assert len(ledger) == 36
    assert all(not str(e.get("out", "")).startswith("/") for e in ledger)
