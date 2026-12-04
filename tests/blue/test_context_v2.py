"""Round-2 tuning, item 2 (2026-11-30): v2-only context management.

The loop re-sends the whole conversation on every model call, so a run's input tokens grow with
the square of its calls (11 of 54 round-1 v2 runs hit the 1,700,000-token ceiling; the prompt
was 4K tokens at call 1 and 64K at call 39). :class:`CompactingLLM` forwards a conversation whose
older tool observations are stubs; these tests pin what is kept, what is cut, and that the
growth of the forwarded prompt per call is bounded. No model, no network."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from bluefakes import calls
from v2kit import FIX_FILE, make_deps, siblings_task, v2cfg
from v2kit import SUBMIT as SUBMIT_V2

from ares.blue.arms.v2 import V2Arm
from ares.blue.arms.v2_sweep import V2SweepArm
from ares.blue.config import V2Config
from ares.blue.context_v2 import (
    CompactingLLM,
    CompactionPolicy,
    CompactionStats,
    compact_messages,
    prompt_chars,
)
from ares.blue.loop import FakeLLM, LLMReply
from ares.blue.prompts import spotlight
from ares.blue.tools.v2_diag import V2Diagnostics

BIG = 16 * 1024  # the largest observation the loop shows (MAX_RESULT_BYTES)
POLICY = CompactionPolicy()


def _conversation(n: int, *, size: int = BIG, tool: str = "read", arg: str = "x" * 2000
                  ) -> list[dict]:  # type: ignore[type-arg]
    """system, the first user message (report + map), then ``n`` (assistant call, result)
    pairs; every result is ``size`` characters and every call carries a 2000-character
    argument (a heredoc or a whole-file write)."""
    msgs: list[dict] = [  # type: ignore[type-arg]
        {"role": "system", "content": "SYSTEM PROMPT"},
        {"role": "user", "content": "REPORT and the repo map " + "m" * 800}]
    for i in range(n):
        msgs.append({"role": "assistant", "content": f"step {i}", "tool_calls": [
            {"id": f"c{i}", "name": tool, "args": {"path": f"f{i}.py", "text": arg}}]})
        msgs.append({"role": "tool", "tool_call_id": f"c{i}", "name": tool,
                     "content": f"result {i}\n" + "y" * (size - 12)})
    return msgs


def test_the_last_observations_stay_full_and_older_ones_become_stubs() -> None:
    msgs = _conversation(12)
    out = compact_messages(msgs, POLICY)
    tools = [m for m in out if m["role"] == "tool"]
    assert len(tools) == 12
    assert [m["content"] for m in tools[-4:]] == [
        m["content"] for m in msgs if m["role"] == "tool"][-4:]  # the last K whole
    old = tools[0]["content"]
    assert len(old) < 800 and old.startswith("result 0\n")  # head kept
    assert "[ARES context:" in old and "characters of this earlier result left out" in old
    assert "run the tool again" in old
    assert old.endswith("y" * POLICY.tail) or old.rstrip().endswith("y" * 20)  # tail kept


def test_pinned_messages_are_never_cut() -> None:
    msgs = _conversation(20)
    msgs[1]["content"] = "REPORT and the repo map " + "m" * 20_000  # a long first message
    msgs.insert(5, {"role": "user", "content": "Phase 2: Sweep. " + "p" * 5000})
    plan_call = {"role": "assistant", "content": "", "tool_calls": [
        {"id": "plan", "name": "finish_analysis", "args": {"invariant": "i" * 3000}}]}
    plan_result = {"role": "tool", "tool_call_id": "plan", "name": "finish_analysis",
                   "content": "analysis recorded " + "a" * 3000}
    msgs[6:6] = [plan_call, plan_result]
    out = compact_messages(msgs, POLICY)
    assert out[0] == msgs[0] and out[1] == msgs[1]  # the system prompt and the first message
    assert out[5] == msgs[5]  # a later user message (a phase brief)
    assert out[6] == plan_call and out[7] == plan_result  # the plan: call and result
    assert len(out) == len(msgs)  # nothing dropped: every call keeps its result


def test_submit_and_back_to_patch_are_pinned_too() -> None:
    msgs = _conversation(20)
    for name in ("back_to_patch", "submit"):
        msgs.insert(8, {"role": "tool", "tool_call_id": f"x{name}", "name": name,
                        "content": "z" * 5000})
    out = compact_messages(msgs, POLICY)
    assert [m for m in out if m.get("name") in ("back_to_patch", "submit")] == [
        m for m in msgs if m.get("name") in ("back_to_patch", "submit")]


def test_the_input_is_never_changed() -> None:
    msgs = _conversation(30)
    before = copy.deepcopy(msgs)
    compact_messages(msgs, POLICY)
    assert msgs == before


def test_short_observations_are_kept_whole_and_old_arguments_are_cut() -> None:
    msgs = _conversation(12, size=300)  # short results
    out = compact_messages(msgs, POLICY)
    assert [m["content"] for m in out if m["role"] == "tool"] == [
        m["content"] for m in msgs if m["role"] == "tool"]
    first_call = out[2]["tool_calls"][0]
    assert len(first_call["args"]["text"]) < 400 and "left out" in first_call["args"]["text"]
    assert first_call["args"]["path"] == "f0.py" and first_call["id"] == "c0"
    assert out[-2]["tool_calls"][0]["args"]["text"] == "x" * 2000  # a recent call is whole


def test_a_very_old_observation_becomes_one_line() -> None:
    out = compact_messages(_conversation(40), POLICY)
    first = [m for m in out if m["role"] == "tool"][0]["content"]
    assert len(first) < 260 and first.startswith("[ARES context: earlier read result")
    assert "It began: 'result 0'" in first


def test_the_graph_query_result_keeps_a_longer_head() -> None:
    msgs = _conversation(10)
    msgs[3]["name"] = "graph_query"
    msgs[3]["content"] = "rows\n" + "r" * 6000
    out = compact_messages(msgs, POLICY)
    assert POLICY.graph_head <= len(out[3]["content"]) < POLICY.graph_head + 200
    assert "PUT" not in out[3]["content"]


def test_the_growth_of_the_forwarded_prompt_per_call_is_bounded() -> None:
    """Each call adds a result of up to 16 KB and an argument of 2 KB. Uncompacted, the prompt
    grows by about 18 KB per call; compacted, after the windows fill it grows by a constant that
    is independent of what the tools return."""
    sizes = {n: prompt_chars(compact_messages(_conversation(n), POLICY)) for n in range(0, 121)}
    full = {n: prompt_chars(_conversation(n)) for n in (40, 120)}
    steps = [sizes[n + 1] - sizes[n] for n in range(0, 120)]
    warm = POLICY.keep_full + POLICY.elide_after + 2 * POLICY.step
    # the window holds keep_full..keep_full+step-1 whole observations, so single calls swing by
    # one observation; over one full step period the growth is the one-line marker and the cut
    # argument of each call, whatever the tools returned
    k = POLICY.step
    per_period = [sizes[n + k] - sizes[n] for n in range(warm, 120 - k)]
    assert max(per_period) <= k * 800, max(per_period)
    assert max(steps) <= BIG + 2500  # even a window call adds one observation at most
    assert sizes[120] < 0.1 * full[120]  # the total at 120 calls is a small fraction
    assert sizes[40] < 0.2 * full[40]
    # linear and shallow: 120 calls cost less than 2x what 60 calls cost plus the window
    assert sizes[120] - sizes[60] < 60 * 800


def test_the_sum_over_a_run_of_prompts_is_far_below_the_uncompacted_sum() -> None:
    """The ceiling counts every call's input tokens: a 60-call run of 8 KB reads."""
    total_full = total_compacted = 0
    for n in range(1, 61):
        conv = _conversation(n, size=8 * 1024)
        total_full += prompt_chars(conv)
        total_compacted += prompt_chars(compact_messages(conv, POLICY))
    assert total_compacted < 0.2 * total_full


def test_a_compacted_message_changes_only_every_step_calls() -> None:
    """The boundary moves `step` observations at a time, so the prefix a provider caches stays
    byte-identical between boundary moves, and a message only ever goes whole -> stub -> line."""
    previous = compact_messages(_conversation(10), POLICY)
    rewrites = 0
    for n in range(11, 60):
        now = compact_messages(_conversation(n), POLICY)
        changed = [i for i in range(len(previous)) if now[i] != previous[i]]
        rewrites += bool(changed)
        for i in changed:  # only ever a step down in size
            assert prompt_chars([now[i]]) <= prompt_chars([previous[i]])
        previous = now
    assert rewrites <= 49 // POLICY.step + 2  # not on every call


def test_a_spotlight_envelope_stays_closed_and_shut_around_a_stub() -> None:
    from ares.blue.loop import ToolOutput

    msgs = _conversation(30)
    for m in msgs:
        if m["role"] == "tool":
            m["content"] = spotlight("read", ToolOutput(text=m["content"], path="f.py"))
    out = compact_messages(msgs, POLICY)
    for m in (x for x in out if x["role"] == "tool"):
        text = m["content"]
        assert text.startswith("<untrusted_code") and text.endswith("\n</untrusted_code>")
        assert text.count("</untrusted_code>") == 1 and text.count("<untrusted_code") == 1
    assert len(out[3]["content"]) < 300  # the oldest is one line inside its envelope


def test_the_stub_is_data_not_an_instruction_to_stop() -> None:
    old = compact_messages(_conversation(12), POLICY)[3]["content"]
    for word in ("budget", "token", "limit", "remaining", "hurry", "wall"):
        assert word not in old.lower()


def test_a_fake_llm_sees_the_compacted_conversation_and_the_client_is_transparent() -> None:
    inner = FakeLLM([LLMReply(text="ok", tokens_in=1, tokens_out=1)] * 2,
                    model_name="m/x", max_output_tokens=777)
    diag = V2Diagnostics()
    llm = CompactingLLM(inner, POLICY, diag)
    assert llm.model_name == "m/x" and llm.max_output_tokens == 777  # forwarded attributes
    msgs = _conversation(20)
    llm.complete(msgs, [], max_tokens=100, timeout=5.0)
    seen = inner.calls[0][0]
    assert prompt_chars(seen) < 0.3 * prompt_chars(msgs)
    assert inner.max_tokens == [100] and inner.timeouts == [5.0]
    assert msgs == _conversation(20)  # the loop's own history is untouched
    ctx = diag.context
    assert ctx["compactions"] == 1 and ctx["observations_compacted"] > 0
    assert ctx["chars_saved"] > 0 and ctx["max_prompt_chars"] == prompt_chars(seen)
    assert llm.stats.per_call[0][0] > llm.stats.per_call[0][1]


def test_a_compaction_error_sends_the_whole_conversation(
        monkeypatch: pytest.MonkeyPatch) -> None:
    inner = FakeLLM([LLMReply(text="ok")])
    diag = V2Diagnostics()
    llm = CompactingLLM(inner, POLICY, diag)

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr("ares.blue.context_v2.compact_messages", boom)
    msgs = _conversation(20)
    llm.complete(msgs, [])
    assert inner.calls[0][0] == msgs and diag.guard["internal_errors"] == 1


def test_the_policy_refuses_a_nonsense_window() -> None:
    with pytest.raises(ValueError, match="at least 1"):
        CompactionPolicy(keep_full=0)
    assert CompactionStats().calls == 0


# --- the arms ------------------------------------------------------------------------------


def _reads(n: int) -> list[LLMReply]:
    return [calls(("read", {"path": "routes.py"})) for _ in range(n)]


def test_the_v2_arm_shows_the_model_compacted_history_and_still_delivers_the_diff(
        tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([*_reads(14), calls(FIX_FILE), calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path), v2cfg(compaction=True)).remediate(task)
    assert res.final_report == "owner check added" and "owner_id != current_user.id" in res.diff
    last = llm.calls[-1][0]
    tools = [m["content"] for m in last if m["role"] == "tool"]
    assert any("[ARES context:" in t for t in tools)  # the model was shown stubs
    first_user = next(m for m in last if m["role"] == "user")["content"]
    assert first_user == llm.calls[0][0][1]["content"]  # the first message is pinned, whole
    note = next(n for n in res.harness_notes if n.startswith("[ARES v2 diagnostics]"))
    ctx = json.loads(note.split("\n", 1)[1])["tuning"]["context"]
    assert ctx["compactions"] == len(llm.calls) and ctx["chars_saved"] > 0


def test_compaction_off_shows_the_whole_history(tmp_path: Path) -> None:
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([*_reads(14), calls(SUBMIT_V2)])
    cfg = v2cfg(compaction=False)
    V2Arm(make_deps(llm, tmp_path), cfg).remediate(task)
    tools = [m["content"] for m in llm.calls[-1][0] if m["role"] == "tool"]
    assert not any("[ARES context:" in t for t in tools)


def test_the_sweep_arm_keeps_the_phase_briefs_and_the_plan_whole(tmp_path: Path) -> None:
    from v2kit import ANALYZE, SUBMIT_REPORT, entry

    task, _ = siblings_task(tmp_path)
    sib = ("graph_query", {"kind": "siblings", "route": "PUT /files/<int:item_id>"})
    done = ("finish_sweep", {"triage": [entry(65, "same-bug"), entry(10, "safe")]})
    llm = FakeLLM([calls(ANALYZE), calls(sib), *_reads(12), calls(done), calls(FIX_FILE),
                   calls("finish_patch"), calls(SUBMIT_REPORT)])
    cfg = v2cfg("ares-blue-v2-sweep", compaction=True)
    V2SweepArm(make_deps(llm, tmp_path), cfg).remediate(task)
    last = llm.calls[-1][0]
    users = [m["content"] for m in last if m["role"] == "user"]
    assert sum("Phase " in u for u in users) == 4  # all four briefs, whole
    analysis = [m for m in last if m.get("name") == "finish_analysis"]
    assert analysis and "[ARES context:" not in analysis[0]["content"]
    calls_ = [tc for m in last for tc in (m.get("tool_calls") or ())
              if tc["name"] == "finish_analysis"]
    assert calls_ and "left out" not in json.dumps(calls_[0]["args"])


def test_the_run_meter_and_the_trace_are_unchanged_by_compaction(tmp_path: Path) -> None:
    """The loop meters the provider's own token counts and counts every tool call: compaction
    changes only what is forwarded."""
    task, _ = siblings_task(tmp_path)
    llm = FakeLLM([*_reads(10), calls(SUBMIT_V2)])
    res = V2Arm(make_deps(llm, tmp_path), v2cfg(compaction=True)).remediate(task)
    assert res.usage.tool_calls == 11 and res.usage.llm_calls == 11


def test_the_config_switch_and_the_shipped_files() -> None:
    from pydantic import ValidationError

    from ares.blue.config import load_v2_config
    from ares.eval.blue.cases import REPO_ROOT

    default = V2Config.model_validate({"arm": "ares-blue-v2"})
    assert default.compaction is False and default.compaction_keep_full == 4  # off since round 3
    for arm in ("ares-blue-v2", "ares-blue-v2-sweep"):
        shipped = load_v2_config(REPO_ROOT / "configs" / "blue" / "v2" / f"{arm}.yaml")
        assert shipped.compaction is False and shipped.compaction_keep_full == 4
    with pytest.raises(ValidationError):
        V2Config.model_validate({"arm": "ares-blue-v2", "compaction_keep_full": 0})
