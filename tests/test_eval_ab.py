"""Tests for the DAG on/off A/B runner (eval/ab.py) and its CLI, all deterministic."""

import json
from types import SimpleNamespace

import ares.cli as cli
from ares.eval.ab import run_ab
from ares.findings import Verdict, VulnClass
from ares.red.engine import Objective, Target
from ares.red.model import ModelReply

_TARGET = Target(base_url="http://127.0.0.1:4001", host="127.0.0.1")
_OBJ = Objective(vuln_classes=(VulnClass.IDOR,), max_steps=40)


def _confirmed() -> SimpleNamespace:
    return SimpleNamespace(verdict=Verdict.CONFIRMED)


def _needs_validation() -> SimpleNamespace:
    return SimpleNamespace(verdict=Verdict.NEEDS_VALIDATION)


class _FakeEngine:
    def __init__(self, findings, steps) -> None:
        self._trace = SimpleNamespace(findings=findings, steps=[None] * steps)

    def run(self, target, objective):  # noqa: ARG002 - fake ignores inputs
        return self._trace


def test_run_ab_tallies_success_and_rounds() -> None:
    def make_engine(name: str, trial: int) -> _FakeEngine:
        if name == "react":
            # Only the first trial confirms (5 rounds); the others fail (unconfirmed / none).
            if trial == 0:
                return _FakeEngine([_confirmed()], 5)
            return _FakeEngine([_needs_validation()], 40)  # a non-confirmed finding is NOT success
        return _FakeEngine([_confirmed()], 3 + trial)  # sdk: all confirm, 3/4/5 rounds

    report = run_ab(make_engine, _TARGET, _OBJ, trials=3)

    react = report.arms["react"]
    assert react.successes == 1
    assert react.success_rate == 1 / 3
    assert react.mean_rounds_on_success == 5.0

    sdk = report.arms["sdk"]
    assert sdk.successes == 3
    assert sdk.success_rate == 1.0
    assert sdk.mean_rounds_on_success == 4.0  # (3+4+5)/3

    d = report.as_dict()
    assert d["trials_per_arm"] == 3
    assert set(d["arms"]) == {"react", "sdk"}


class _StopClient:
    def complete(self, messages, tools):  # noqa: ARG002 - fake ignores inputs
        return ModelReply(text="stop", tool_call=None)


def test_cli_ab_writes_report(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cli, "_build_client", lambda: _StopClient())
    out = tmp_path / "ab.json"
    rc = cli.main(
        [
            "ab", "--target", "juice-shop", "--base-url", "http://127.0.0.1:3000",
            "--identity", "alice=jwtA", "--identity", "bob=jwtB",
            "--trials", "1", "--out", str(out),
        ]
    )
    assert rc == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["trials_per_arm"] == 1
    # Both arms ran; the stop-client confirms nothing.
    assert report["arms"]["react"]["trials"] == 1
    assert report["arms"]["sdk"]["trials"] == 1
    assert report["arms"]["react"]["successes"] == 0
    assert report["arms"]["sdk"]["successes"] == 0
