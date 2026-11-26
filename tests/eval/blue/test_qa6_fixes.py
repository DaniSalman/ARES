"""QA round 6 fixes: the CLI spend cap fails closed, reconcile of stale reservations,
the safe ``--env-file`` parser, explicit planned arms, and the Makefile's cap."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ares.cli import _max_spend, _require_spend_cap, _spend_ledger, load_env_file, main
from ares.eval.blue import spend
from ares.eval.blue.protocol import Budget
from ares.eval.blue.select import IncompleteScreenError, select_champion

ROOT = Path(__file__).resolve().parents[3]
BUDGET = Budget(max_tokens=1_000_000, max_tool_calls=40, max_wall_s=900)


# --- QA6-2: a cap must be finite and positive -------------------------------- #


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "0", "-1"])
def test_the_cli_refuses_a_non_finite_or_non_positive_cap(
        raw: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARES_MAX_SPEND_USD", raw)
    with pytest.raises(ValueError, match="finite, positive"):
        _max_spend(None)
    monkeypatch.delenv("ARES_MAX_SPEND_USD")
    with pytest.raises(ValueError, match="finite, positive"):
        _max_spend(float(raw))
    assert _max_spend(1.9) == 1.9


@pytest.mark.parametrize("cap", [float("nan"), float("inf"), 0.0, -1.0, True])
def test_reserve_refuses_an_invalid_cap(tmp_path: Path, cap: float) -> None:
    with pytest.raises(spend.LedgerError):
        spend.reserve(tmp_path / "g.jsonl", worst=0.1, cap=cap, out="/o", run_id="r",
                      attempt=1, price_source="t")
    assert not (tmp_path / "g.jsonl").exists()


# --- QA6-1: one canonical ledger path ---------------------------------------- #


def test_the_default_and_given_ledger_paths_are_resolved(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARES_SPEND_LEDGER", raising=False)
    default = _spend_ledger(None)
    assert default.is_absolute() and default == default.resolve()
    real = tmp_path / "real"
    real.mkdir()
    (tmp_path / "link").symlink_to(real)
    assert _spend_ledger(str(tmp_path / "link" / "s.jsonl")) == (real / "s.jsonl").resolve()


# --- QA6-M2: a priced model needs a cap -------------------------------------- #


def test_a_priced_model_without_a_cap_is_refused() -> None:
    with pytest.raises(ValueError, match="no spend cap"):
        _require_spend_cap("deepseek/deepseek-chat", BUDGET, None)
    _require_spend_cap("deepseek/deepseek-chat", BUDGET, 1.9)  # capped: fine
    _require_spend_cap("", BUDGET, None)  # no model: unpriced, costs nothing


def test_the_cli_refuses_an_uncapped_priced_run_before_any_sandbox(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    from miniapp import mini_case

    monkeypatch.delenv("ARES_MAX_SPEND_USD", raising=False)
    monkeypatch.setenv("ARES_MODEL_NAME", "deepseek/deepseek-chat")
    manifest = tmp_path / "m.yaml"
    manifest.write_text("cases: []\n")
    monkeypatch.setattr("ares.eval.blue.cases.load_manifest",
                        lambda _p: type("M", (), {"cases": (mini_case(),)})())

    def no_runtime() -> None:
        raise AssertionError("the cap check must come before the sandbox")

    monkeypatch.setattr("ares.eval.blue.sandbox.available_runtime", no_runtime)
    rc = main(["eval", "blue", "--split", "dev", "--manifest", str(manifest),
               "--out", str(tmp_path / "o")])
    assert rc == 2
    assert "no spend cap" in capsys.readouterr().err
    assert not (tmp_path / "o").exists()


# --- killed-process reservations: pending / reconcile ------------------------- #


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


def _stale(ledger: Path) -> str:
    """A reservation whose process died before it settled."""
    rid = spend.reserve(ledger, worst=0.42, cap=1.9, out="/o", run_id="killed",
                        attempt=1, price_source="t")
    assert rid is not None
    _orphan(ledger, rid)
    return rid


def test_spend_pending_and_reconcile_release_a_stale_reservation(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _stale(ledger)
    assert spend.spend_so_far(ledger) == pytest.approx(0.42)
    assert main(["eval", "spend", "--spend-ledger", str(ledger), "pending"]) == 0
    listed = json.loads(capsys.readouterr().out)["pending"]
    assert [r["reservation"] for r in listed] == [rid]

    assert main(["eval", "spend", "--spend-ledger", str(ledger), "reconcile", rid,
                 "--cost", "0.003", "--note", "provider usage page"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == spend.RECONCILED and out["spent_usd"] == pytest.approx(0.003)
    (entry,) = spend.read_entries(ledger)
    assert entry["status"] == spend.RECONCILED and entry["reserved_usd"] == 0.42
    assert spend.pending(ledger) == []
    # once reconciled, neither a second reconcile nor a late settle can rewrite it
    assert main(["eval", "spend", "--spend-ledger", str(ledger), "reconcile", rid,
                 "--cost", "0"]) == 2
    with pytest.raises(spend.LedgerError):
        spend.settle(ledger, rid, cost=0.0, stopped_by="submit")


@pytest.mark.parametrize("cost", ["nan", "inf", "-0.01"])
def test_reconcile_refuses_an_invalid_cost(tmp_path: Path, cost: str) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _stale(ledger)
    assert main(["eval", "spend", "--spend-ledger", str(ledger), "reconcile", rid,
                 "--cost", cost]) == 2
    assert spend.read_entries(ledger)[0]["status"] == spend.RESERVED


def test_reconcile_refuses_an_unknown_or_settled_reservation(tmp_path: Path) -> None:
    ledger = tmp_path / "g.jsonl"
    rid = _stale(ledger)
    spend.settle(ledger, rid, cost=0.01, stopped_by="submit")
    for target in (rid, "nope"):
        with pytest.raises(spend.LedgerError, match="not pending"):
            spend.reconcile(ledger, target, cost=0.0)
    assert spend.spend_so_far(ledger) == pytest.approx(0.01)


# --- --env-file: parsed, never sourced ---------------------------------------- #


def test_env_file_is_parsed_not_sourced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("QA6_A", "QA6_B", "QA6_C", "QA6_D", "QA6_SET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("QA6_SET", "from-the-environment")
    marker = tmp_path / "pwned"
    env = tmp_path / ".env"
    env.write_text("# comment\n\nQA6_A=plain\nexport QA6_B='quoted value'\n"
                   f'QA6_C="$(touch {marker})"\nQA6_D=a=b#c\nQA6_SET=from-the-file\n')
    keys = load_env_file(env)
    assert keys == ["QA6_A", "QA6_B", "QA6_C", "QA6_D"]
    assert os.environ["QA6_A"] == "plain" and os.environ["QA6_B"] == "quoted value"
    assert os.environ["QA6_C"] == f"$(touch {marker})" and not marker.exists()
    assert os.environ["QA6_D"] == "a=b#c"
    assert os.environ["QA6_SET"] == "from-the-environment"  # a set variable wins


def test_env_file_cannot_switch_langsmith_tracing_on(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LANGCHAIN_TRACING_V2", raising=False)
    monkeypatch.delenv("ARES_ALLOW_LANGSMITH", raising=False)
    env = tmp_path / ".env"
    env.write_text("LANGCHAIN_TRACING_V2=true\n")
    load_env_file(env)
    assert os.environ["LANGCHAIN_TRACING_V2"] == "false"


def test_a_malformed_env_line_is_refused_without_echoing_it(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    env = tmp_path / ".env"
    env.write_text("not a pair SECRET-VALUE-not-echoed\n")
    assert main(["--env-file", str(env), "scope-check", "127.0.0.1"]) == 2
    err = capsys.readouterr().err
    assert "not a KEY=VALUE line" in err and "SECRET-VALUE" not in err


# --- select: planned arms are explicit ---------------------------------------- #


def test_select_champion_requires_the_planned_arms() -> None:
    with pytest.raises(TypeError):
        select_champion([], ["d1"])  # type: ignore[call-arg]
    with pytest.raises(IncompleteScreenError, match="empty"):
        select_champion([], ["d1"], planned_arms=())


# --- Makefile: the dev screen is capped; .env is never sourced ----------------- #


def test_make_eval_dev_passes_a_cap_and_never_sources_env() -> None:
    mk = (ROOT / "Makefile").read_text()
    target = mk[mk.index("eval-dev:"):]
    target = target[:target.index("\n\n")]
    assert "--max-spend-usd $(MAX_SPEND_USD)" in target and "--env-file .env" in target
    assert re.search(r"^MAX_SPEND_USD \?= 1\.90$", mk, re.M)
    assert not re.search(r"(^|[\s;])(\.|source)\s+\S*\.env\b", mk, re.M)
    assert "set -a" not in mk
