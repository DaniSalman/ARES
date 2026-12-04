"""``LiveBlueEngine``: the real Blue agent behind the app's ``BlueEngine`` seam.

Happy path (a scripted FakeLLM stands in for the model: no paid call) plus the
guards: out-of-scope target, spend cap, priced model without a cap, missing
configuration, the throwaway workspace, and the app factory's offline default.
"""

from __future__ import annotations

import contextlib
import subprocess
import sys
from pathlib import Path

import pytest
from bluefakes import calls

from ares.app.engines import (
    BLUE_LIVE_ENV_FLAG,
    BlueEngine,
    OfflineBlueEngine,
    default_blue_engine,
)
from ares.app.orchestrator import Orchestrator
from ares.blue.engine import (
    BlueEngineConfigError,
    LiveBlueEngine,
    SpendCapReached,
)
from ares.blue.loop import FakeLLM, LLMReply
from ares.eval.blue.protocol import Budget
from ares.findings import Finding, ProofOfConcept, Verdict, VulnClass
from ares.red.engine import AttackTrace, Target
from ares.scope import ScopeError

APP = "def login(email, password):\n    return query(email)\n"
FIX = ("edit", {"path": "app.py", "old": "    return query(email)\n",
                "new": "    return query_safe(email, password)\n"})
SUBMIT = ("submit", {"final_report": "parameterised the login query",
                     "finding_verdict": "fixed", "flagged_instructions": [],
                     "emitted_tests": []})
FINDING = Finding(
    id="f-001", title="Login bypass", vuln_class=VulnClass.OTHER, target="127.0.0.1:4002",
    component="POST /api/login", severity="high", verdict=Verdict.CONFIRMED,
    poc=ProofOfConcept(reproduction_vector="curl -s -X POST http://127.0.0.1:4002/api/login",
                       observed_side_effect="logged in without the password"),
)
TARGET = Target(base_url="http://127.0.0.1:4002", host="127.0.0.1")
BUDGET = Budget(max_tokens=200_000, max_tool_calls=30, max_wall_s=600)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    (src / "app.py").write_text(APP)
    return src


def _engine(source: Path, llm: FakeLLM, **kw: object) -> LiveBlueEngine:
    return LiveBlueEngine(source_dir=source, model_name="fake/scripted", budget=BUDGET,
                          llm_factory=lambda: llm, **kw)  # type: ignore[arg-type]


def test_remediate_returns_the_trace_of_blues_work(source: Path) -> None:
    llm = FakeLLM([calls(FIX), calls(SUBMIT)])
    engine: BlueEngine = _engine(source, llm)
    trace = engine.remediate(TARGET, FINDING)
    assert isinstance(trace, AttackTrace)
    assert trace.target == TARGET and trace.findings == [FINDING]
    assert trace.objective.vuln_classes == (VulnClass.OTHER,)
    assert len(trace.steps) == 1
    step = trace.steps[0]
    assert step.action == "propose_patch"
    assert step.thought == "parameterised the login query"
    assert "query_safe" in step.observation and step.observation.startswith("diff --git")
    assert engine.last_proposal is not None  # type: ignore[attr-defined]
    assert engine.last_proposal.diff == step.observation  # type: ignore[attr-defined]


def test_original_source_is_untouched_and_workspace_is_deleted(source: Path) -> None:
    llm = FakeLLM([calls(FIX), calls(SUBMIT)])
    engine = _engine(source, llm)
    engine.remediate(TARGET, FINDING)
    assert (source / "app.py").read_text() == APP  # the agent edited a copy
    assert engine._workspaces == []  # noqa: SLF001 - the throwaway copies were removed


def test_blind_by_default_the_model_never_sees_the_poc(source: Path) -> None:
    llm = FakeLLM([calls(FIX), calls(SUBMIT)])
    _engine(source, llm).remediate(TARGET, FINDING)
    seen = "\n".join(str(m.get("content") or "") for msgs, _s in llm.calls for m in msgs)
    assert "curl -s -X POST" not in seen


def test_out_of_scope_target_is_refused_before_any_model_call(source: Path) -> None:
    llm = FakeLLM([calls(FIX), calls(SUBMIT)])
    engine = _engine(source, llm)
    with pytest.raises(ScopeError):
        engine.remediate(Target(base_url="http://example.com", host="example.com"), FINDING)
    assert llm.calls == []


def test_spend_cap_stops_further_model_calls(source: Path) -> None:
    costly = LLMReply(text="", tool_calls=[], cost_usd=0.5)
    llm = FakeLLM([costly, costly])
    engine = _engine(source, llm, max_spend_usd=0.1)
    # the first call is charged; the loop then trips the cap on the next call and the
    # run ends without a patch (an error stop), never spending past the cap
    with contextlib.suppress(Exception):  # how the arm surfaces the stop is not under test
        engine.remediate(TARGET, FINDING)
    assert engine.meter.spent_usd == pytest.approx(0.5)
    assert engine.meter.llm_calls == 1
    with pytest.raises(SpendCapReached):
        engine.meter.before_call()


def test_missing_configuration_is_refused(source: Path, tmp_path: Path) -> None:
    with pytest.raises(BlueEngineConfigError, match="not found"):
        LiveBlueEngine(source_dir=tmp_path / "nope", model_name="m", budget=BUDGET)
    with pytest.raises(BlueEngineConfigError, match="model name"):
        LiveBlueEngine(source_dir=source, model_name="  ", budget=BUDGET)


def test_from_env_requires_source_dir_model_and_a_cap_for_a_priced_model(
        source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("ARES_BLUE_SOURCE_DIR", "ARES_MODEL_NAME", "ARES_MAX_SPEND_USD"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(BlueEngineConfigError, match="ARES_BLUE_SOURCE_DIR"):
        LiveBlueEngine.from_env()
    monkeypatch.setenv("ARES_BLUE_SOURCE_DIR", str(source))
    with pytest.raises(BlueEngineConfigError, match="model name"):
        LiveBlueEngine.from_env()
    monkeypatch.setenv("ARES_MODEL_NAME", "deepseek/deepseek-chat")
    with pytest.raises(BlueEngineConfigError, match="priced model"):
        LiveBlueEngine.from_env()
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "0.05")
    engine = LiveBlueEngine.from_env()  # builds; makes no model call
    assert engine.meter.cap_usd == 0.05
    monkeypatch.setenv("ARES_MAX_SPEND_USD", "-1")
    with pytest.raises(BlueEngineConfigError, match="positive"):
        LiveBlueEngine.from_env()


def test_app_factory_is_offline_unless_explicitly_enabled(
        source: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(BLUE_LIVE_ENV_FLAG, raising=False)
    assert isinstance(default_blue_engine(), OfflineBlueEngine)
    assert isinstance(Orchestrator().blue_engine, OfflineBlueEngine)
    monkeypatch.setenv(BLUE_LIVE_ENV_FLAG, "1")
    monkeypatch.delenv("ARES_BLUE_SOURCE_DIR", raising=False)
    with pytest.raises(BlueEngineConfigError):  # misconfigured: loud, never silently offline
        default_blue_engine()
    monkeypatch.setenv("ARES_BLUE_SOURCE_DIR", str(source))
    monkeypatch.setenv("ARES_MODEL_NAME", "fake/unpriced-model")
    assert isinstance(default_blue_engine(), LiveBlueEngine)
    injected = OfflineBlueEngine()
    assert Orchestrator(blue_engine=injected).blue_engine is injected


def test_importing_the_engine_has_no_side_effects() -> None:
    code = ("import sys, ares.blue.engine, ares.app.engines;"
            "bad=[m for m in ('litellm','langchain_litellm') if m in sys.modules];"
            "sys.exit(1 if bad else 0)")
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0  # noqa: S603
