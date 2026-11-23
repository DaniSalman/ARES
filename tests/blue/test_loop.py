"""BlueLoop, BudgetMeter and FakeLLM (explore-blue-architectures tasks 1.2, 3.2a).

Spec "Shared loop with budget and usage", scenario "Budget exhaustion".
"""

from __future__ import annotations

import pytest
from bluefakes import (
    FakeClock,
    NoArgs,
    big_tool,
    calls,
    echo_tool,
    exit_tool,
    raising_tool,
    say,
)

from ares.blue.loop import (
    MAX_RESULT_BYTES,
    NUDGE,
    BlueLoop,
    BlueTool,
    BudgetExhausted,
    BudgetMeter,
    FakeLLM,
    FakeLLMExhausted,
    LLMReply,
    cap_text,
)
from ares.eval.blue.protocol import Budget, Usage


def _budget(**over: float) -> Budget:
    fields = {"max_tokens": 10_000, "max_tool_calls": 50, "max_wall_s": 600.0,
              "max_retest_calls": 5}
    fields.update(over)
    return Budget(**fields)  # type: ignore[arg-type]


def _loop(script: list, meter: BudgetMeter | None = None, *extra, agent: str = "main",
          seen: list[str] | None = None) -> tuple[BlueLoop, FakeLLM]:
    llm = FakeLLM(script)
    tools = [echo_tool(calls=seen), exit_tool(), *extra]
    return BlueLoop(llm, tools, meter or BudgetMeter(_budget()), agent=agent), llm


def _tool_texts(messages: list[dict]) -> list[str]:
    return [m["content"] for m in messages if m["role"] == "tool"]


# --------------------------------------------------------------------------- #
# Spec scenario "Budget exhaustion"
# --------------------------------------------------------------------------- #


def test_budget_exhaustion_stops_the_loop_at_max_tool_calls() -> None:
    meter = BudgetMeter(_budget(max_tool_calls=2))
    seen: list[str] = []
    loop, llm = _loop([calls(("echo", {"text": "a"})), calls(("echo", {"text": "b"})),
                       calls(("echo", {"text": "c"})), calls("submit")], meter, seen=seen)
    out = loop.run("sys", [{"role": "user", "content": "go"}], ["echo"])
    assert out.stopped_by == "budget" and "tool-call" in out.reason
    assert out.exit_args is None and out.exit_tool is None
    assert seen == ["a", "b"]
    assert meter.usage.tool_calls == 2 and meter.exhausted
    assert len(llm.calls) == 2  # no model call once the tool-call budget is spent


def test_budget_exhaustion_mid_reply_skips_the_remaining_calls() -> None:
    meter = BudgetMeter(_budget(max_tool_calls=2))
    seen: list[str] = []
    loop, _ = _loop([calls(*[("echo", {"text": t}) for t in "abc"]), calls("submit")], meter,
                    seen=seen)
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "budget"
    assert seen == ["a", "b"] and meter.usage.tool_calls == 2
    assert _tool_texts(out.messages)[-1].startswith("not executed: tool-call budget")


def test_submit_counts_as_a_tool_call() -> None:
    meter = BudgetMeter(_budget(max_tool_calls=1))
    loop, _ = _loop([calls("echo"), calls("submit")], meter)
    assert loop.run("sys", [], ["echo"]).stopped_by == "budget"


def test_token_budget_stops_before_the_next_model_call() -> None:
    meter = BudgetMeter(_budget(max_tokens=30))
    loop, llm = _loop([calls("echo", tokens=20), calls("echo")], meter)
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "budget" and "token" in out.reason
    assert len(llm.calls) == 1
    assert meter.usage.tokens_in + meter.usage.tokens_out == 40  # overshoot is recorded


def test_wall_time_budget_counts_tool_time() -> None:
    clock = FakeClock()
    meter = BudgetMeter(_budget(max_wall_s=5.0), clock=clock)

    def slow(_a: object) -> str:
        clock.advance(6.0)
        return "slow"

    loop, llm = _loop([calls("slow"), calls("submit")], meter,
                      BlueTool("slow", "shell", "takes time", NoArgs, slow))
    out = loop.run("sys", [], ["slow"])
    assert out.stopped_by == "budget" and "wall" in out.reason
    assert meter.usage.wall_s == pytest.approx(6.0)
    assert len(llm.calls) == 1


# --------------------------------------------------------------------------- #
# Shared meter, carve()
# --------------------------------------------------------------------------- #


def test_two_loops_on_one_meter_sum_usage() -> None:
    meter = BudgetMeter(_budget())
    a, _ = _loop([calls("echo", tokens=5), calls("submit", tokens=7)], meter, agent="finder")
    b, _ = _loop([calls("echo", "echo", tokens=11), calls("submit", tokens=13)], meter,
                 agent="patcher")
    assert a.run("sys", [], ["echo"]).stopped_by == "submit"
    after_a = meter.usage
    assert b.run("sys", [], ["echo"]).stopped_by == "submit"
    u = meter.usage
    assert after_a.tool_calls == 2 and after_a.llm_calls == 2
    assert u.tool_calls == 2 + 3 and u.llm_calls == 4
    assert u.tokens_in == 5 + 7 + 11 + 13 and u.tokens_out == u.tokens_in


def test_carve_enforces_its_own_cap_and_charges_the_parent() -> None:
    parent = BudgetMeter(_budget(max_tokens=1000, max_tool_calls=10, max_wall_s=100.0,
                                 max_retest_calls=5))
    child = parent.carve(0.5)
    assert child.budget == Budget(max_tokens=500, max_tool_calls=5, max_wall_s=50.0,
                                  max_retest_calls=2)
    child.charge(Usage(tool_calls=5, tokens_in=100))
    assert child.exhausted and not parent.exhausted
    assert parent.usage.tool_calls == 5 and parent.usage.tokens_in == 100
    with pytest.raises(BudgetExhausted):
        child.require(tool_calls=1)
    parent.require(tool_calls=5)  # the parent still has room


def test_carved_meter_is_limited_by_what_the_parent_has_left() -> None:
    parent = BudgetMeter(_budget(max_tool_calls=10))
    child = parent.carve(1.0)
    parent.charge(Usage(tool_calls=9))  # spent elsewhere (e.g. the ranker)
    assert child.remaining().tool_calls == 1
    child.charge(Usage(tool_calls=1))
    assert child.exhausted and parent.exhausted


def test_carved_samples_never_exceed_the_case_budget() -> None:
    root = BudgetMeter(_budget(max_tokens=1001, max_tool_calls=31, max_wall_s=90.0,
                               max_retest_calls=5))
    reserve = 0.10
    pool = root.remaining()
    subs = [root.carve((1 - reserve) / 3) for _ in range(1)]
    left = root.remaining()  # carving charges nothing
    assert left == pool
    subs += [root.carve((1 - reserve) / 3) for _ in range(2)]
    assert sum(s.budget.max_tokens for s in subs) <= 1001
    assert sum(s.budget.max_tool_calls for s in subs) <= 31
    for s in subs:  # each sample spends its whole cap
        s.charge(Usage(tokens_in=s.budget.max_tokens, tool_calls=s.budget.max_tool_calls))
    assert root.usage.within(root.budget)


def test_loop_on_a_carved_meter_stops_at_the_sub_cap() -> None:
    root = BudgetMeter(_budget(max_tool_calls=10))
    sub = root.carve(0.3)  # 3 tool calls
    loop, _ = _loop([calls("echo")] * 5, sub)
    assert loop.run("sys", [], ["echo"]).stopped_by == "budget"
    assert sub.usage.tool_calls == 3 and root.usage.tool_calls == 3


def test_carve_rejects_bad_fractions_and_empty_budgets() -> None:
    meter = BudgetMeter(_budget(max_tool_calls=1))
    for bad in (0, -0.1, 1.5):
        with pytest.raises(ValueError):
            meter.carve(bad)
    with pytest.raises(BudgetExhausted):
        meter.carve(0.5)  # half of one tool call rounds down to zero


# --------------------------------------------------------------------------- #
# Nudge / no_tool, exits, refusals, errors, caps
# --------------------------------------------------------------------------- #


def test_no_tool_reply_gets_one_nudge_and_three_stop_the_loop() -> None:
    loop, llm = _loop([say("a"), say("b"), say("c"), calls("submit")])
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "no_tool"
    nudges = [m for m in out.messages if m["role"] == "user" and m["content"] == NUDGE]
    assert len(nudges) == 2  # replies 1 and 2 are nudged; reply 3 stops the run
    assert len(llm.calls) == 3


def test_a_tool_call_resets_the_no_tool_streak() -> None:
    loop, _ = _loop([say(), say(), calls("echo"), say(), say(), calls("submit")])
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "submit"


def test_disallowed_tool_is_refused_and_counted() -> None:
    meter = BudgetMeter(_budget())
    seen: list[str] = []
    loop, llm = _loop([calls(("edit", {"text": "x"}), ("echo", {"text": "ok"})),
                       calls("submit")], meter, echo_tool("edit", calls=seen))
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "submit"
    offered = [s["function"]["name"] for s in llm.calls[0][1]]
    assert offered == ["echo", "submit"]
    texts = _tool_texts(out.messages)
    assert texts[0].startswith("error: tool 'edit' is not available")
    assert seen == []  # never executed
    assert meter.usage.tool_calls == 3


def test_exit_tools_phase_exit_and_failed_exit_continues() -> None:
    loop, _ = _loop([calls(("done", {"text": "1"})), calls(("done", {"text": "2"}))],
                    None, exit_tool("done", fail_first=1))
    out = loop.run("sys", [], ["echo"], exit_tools=["done"])
    assert out.stopped_by == "phase_exit" and out.exit_tool == "done"
    assert out.exit_args == {"text": "2"} and out.exit_data == {"text": "2"}
    assert _tool_texts(out.messages)[0] == "error: not yet"


def test_submit_ends_the_run_and_later_calls_are_not_run() -> None:
    seen: list[str] = []
    loop, _ = _loop([calls(("submit", {"text": "r"}), ("echo", {"text": "late"}))], seen=seen)
    out = loop.run("sys", [{"role": "user", "content": "go"}], ["echo"])
    assert out.stopped_by == "submit" and out.exit_args == {"text": "r"}
    assert seen == [] and _tool_texts(out.messages)[-1].startswith("not executed")
    assert out.messages[0] == {"role": "user", "content": "go"}  # no system prompt


def test_tool_exceptions_and_bad_args_become_error_results() -> None:
    loop, _ = _loop([calls("boom", ("echo", {"nope": 1})), calls("submit")], None,
                    raising_tool())
    out = loop.run("sys", [], ["echo", "boom"])
    assert out.stopped_by == "submit"
    boom, bad = _tool_texts(out.messages)[:2]
    assert boom == "error: boom failed: ZeroDivisionError: kaboom"
    assert bad.startswith("error: invalid arguments for echo")


def test_tool_results_are_capped_with_a_marker() -> None:
    loop, _ = _loop([calls("big"), calls("submit")], None, big_tool(size=40_000))
    out = loop.run("sys", [], ["big"])
    text = _tool_texts(out.messages)[0]
    assert len(text.encode()) <= MAX_RESULT_BYTES
    assert "[truncated: 40000 bytes total" in text
    assert cap_text("short") == "short"
    multibyte = cap_text("é" * 20_000)
    assert len(multibyte.encode()) <= MAX_RESULT_BYTES and "truncated" in multibyte


def test_system_prompt_and_tool_ids_reach_the_model() -> None:
    loop, llm = _loop([LLMReply(tool_calls=[{"id": "", "name": "echo", "args": {}},
                                            {"id": "", "name": "echo", "args": {}}]),
                       calls("submit")])
    loop.run("the system", [{"role": "user", "content": "task"}], ["echo"])
    first, second = llm.calls[0][0], llm.calls[1][0]
    assert first[0] == {"role": "system", "content": "the system"}
    ids = [tc["id"] for tc in second[2]["tool_calls"]]
    assert len(set(ids)) == 2 and all(ids)
    assert [m["tool_call_id"] for m in second[3:5]] == ids


def test_unknown_tools_and_missing_exit_are_rejected() -> None:
    loop, _ = _loop([])
    with pytest.raises(ValueError, match="unknown tools"):
        loop.run("sys", [], ["nope"])
    with pytest.raises(ValueError, match="exit tool"):
        loop.run("sys", [], ["echo"], exit_tools=[])


def test_fake_llm_fails_loudly_when_exhausted() -> None:
    loop, _ = _loop([calls("echo")])
    with pytest.raises(FakeLLMExhausted, match="exhausted after 1"):
        loop.run("sys", [], ["echo"])
