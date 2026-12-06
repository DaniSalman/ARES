"""The real Blue agent's code path in the game, with a scripted model (no paid call)."""

from __future__ import annotations

import pytest

from ares.blue.loop import FakeLLM, LLMReply
from ares.eval.blue.protocol import Budget
from ares.game_v0.blue_live import LiveBlueAdapter
from ares.game_v0.fakes import FakeRed
from ares.game_v0.models import Outcome, Status
from ares.game_v0.orchestrator import Game
from ares.scope import ScopeError

from .conftest import DOC, candidate

BUDGET = Budget(max_tokens=200_000, max_tool_calls=30, max_wall_s=600)
OLD = "def doc_allowed(raw, owner, user):\n    return True"
NEW = "def doc_allowed(raw, owner, user):\n    return owner == user"
SUBMIT = {"final_report": "added an ownership check", "finding_verdict": "fixed",
          "flagged_instructions": [], "emitted_tests": []}


def _reply(name: str, args: dict, cost: float = 0.01) -> LLMReply:
    return LLMReply(tool_calls=[{"id": f"call-{name}", "name": name, "args": args}],
                    tokens_in=10, tokens_out=10, cost_usd=cost)


def _adapter(config, llm, **kw):
    kw.setdefault("max_spend_usd", 1.0)
    return LiveBlueAdapter(target_url=config.target_url, model_name="fake/scripted",
                           arm="ares-blue-single", budget=BUDGET, llm_factory=lambda: llm, **kw)


def test_real_blue_code_fixes_a_finding_inside_the_game(repo, config, run_dir):
    llm = FakeLLM([_reply("edit", {"path": "app.py", "old": OLD, "new": NEW}),
                   _reply("submit", SUBMIT)])
    blue = _adapter(config, llm)
    red = FakeRed(explores=[[candidate(*DOC)]])
    log = Game(config, red, blue, repo, run_dir, "t1").play()

    assert log.outcome is Outcome.HARDENED
    assert log.findings[0].status is Status.FIXED
    assert log.spend_usd == pytest.approx(0.02)  # two metered model calls
    assert blue.rationales == ["added an ownership check"]
    # blind: what the model was shown never contains the exploit's request
    shown = " ".join(str(m) for messages, _ in llm.calls for m in messages)
    assert "id=2" not in shown and "/doc" in shown


def test_a_spend_cap_is_required_and_scope_is_checked(repo, config):
    with pytest.raises(ValueError, match="spend cap"):
        _adapter(config, FakeLLM([]), max_spend_usd=0)
    outside = config.model_copy(update={"target_url": "http://example.com:80"})
    adapter = _adapter(outside, FakeLLM([]))
    from ares.game_v0.adapters import RemediationRequest
    request = RemediationRequest(finding_id="f", vuln_class="idor", component="/doc",
                                 description="d", workspace=repo, protected_paths=[], attempt=1)
    with pytest.raises(ScopeError):
        adapter.remediate(request)
