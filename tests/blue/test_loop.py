"""BlueLoop, BudgetMeter and FakeLLM (explore-blue-architectures tasks 1.2, 3.2a).

Spec "Shared loop with budget and usage", scenario "Budget exhaustion".
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from bluefakes import (
    FakeClock,
    NoArgs,
    RecordingTracer,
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
    ZERO,
    Allowance,
    BlueLoop,
    BlueTool,
    BudgetExhausted,
    BudgetMeter,
    FakeLLM,
    FakeLLMExhausted,
    LLMReply,
    cap_text,
    estimate_input_tokens,
    nudge,
    tool_call,
    trailing_json_object,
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


def _first_prompt_estimate() -> int:
    loop, _ = _loop([])
    schemas = [loop.tools[n].schema() for n in sorted(("echo", "submit"))]
    return estimate_input_tokens([{"role": "system", "content": "sys"}], schemas)


def test_token_budget_stops_before_the_next_model_call() -> None:
    est = _first_prompt_estimate()
    meter = BudgetMeter(_budget(max_tokens=est + 300))
    first = LLMReply(tool_calls=[tool_call("echo")], tokens_in=est, tokens_out=270)
    loop, llm = _loop([first, calls("echo")], meter)
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "budget" and "token" in out.reason
    assert len(llm.calls) == 1  # 30 tokens left cannot hold the next prompt
    assert llm.max_tokens == [300]  # remaining - estimate
    assert meter.usage.tokens_in + meter.usage.tokens_out == est + 270
    assert meter.token_overshoot == 0


# --------------------------------------------------------------------------- #
# M1 fix 6: the token cap is never exceeded by a call the loop could foresee
# --------------------------------------------------------------------------- #


def test_estimate_is_offline_and_byte_based() -> None:
    """QA2-2: UTF-8 bytes / 2 per message + 8 per message + schema bytes / 2."""
    msgs = [{"role": "user", "content": "x" * 300}]
    est = estimate_input_tokens(msgs, [])
    assert est == -(-len(json.dumps(msgs[0]).encode()) // 2) + 8
    schema = {"type": "function"}
    assert estimate_input_tokens(msgs, [schema]) == est + -(-len(json.dumps(schema)) // 2)
    cjk = [{"role": "user", "content": "漢" * 300}]  # 3 UTF-8 bytes each: >= 1 token/char
    assert estimate_input_tokens(cjk, []) >= 450


def test_a_known_model_is_clamped_even_when_the_backend_states_no_limit() -> None:
    """QA2-1: litellm's offline map caps a known model whatever the backend says."""
    llm = FakeLLM([calls(("submit", {"text": "done"}))], model_name="deepseek/deepseek-chat")
    meter = BudgetMeter(_budget(max_tokens=200_000))
    BlueLoop(llm, [exit_tool()], meter).run("s", [{"role": "user", "content": "r"}], [])
    assert llm.max_tokens[0] == 8192
    unknown = FakeLLM([calls(("submit", {"text": "done"}))])  # unmapped, no stated limit
    BlueLoop(unknown, [exit_tool()], BudgetMeter(_budget(max_tokens=200_000))).run(
        "s", [{"role": "user", "content": "r"}], [])
    assert unknown.max_tokens[0] is not None and unknown.max_tokens[0] > 8192


def test_a_prompt_that_does_not_fit_never_reaches_the_backend() -> None:
    meter = BudgetMeter(_budget(max_tokens=_first_prompt_estimate()))  # estimate == left
    loop, llm = _loop([], meter)  # an empty script would raise if it were called
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "budget" and "next prompt" in out.reason
    assert llm.calls == [] and meter.usage == Usage()


def test_every_call_is_capped_at_remaining_minus_estimate() -> None:
    meter = BudgetMeter(_budget(max_tokens=5_000))
    expected: list[int] = []

    def step(messages: Any, schemas: Any) -> LLMReply:
        expected.append(meter.remaining().tokens - estimate_input_tokens(messages, schemas))
        return calls("echo", tokens=100)

    loop, llm = _loop([step, step, step, calls("submit")], meter)
    assert loop.run("sys", [], ["echo"]).stopped_by == "submit"
    # the first call uses the offline estimate; later ones the provider-reported size
    # of the previous prompt plus the estimate of what was added (QA3-3): never lower
    assert llm.max_tokens[0] == expected[0]
    assert all(m is not None and m >= e for m, e in zip(llm.max_tokens[1:3], expected[1:],
                                                         strict=True))
    assert all(m and m > 0 for m in llm.max_tokens)


def test_the_next_call_estimate_anchors_on_the_reported_prompt_size() -> None:
    """QA3-3: only the NEXT call is estimated; a provider-reported prompt size replaces
    the (about 2x high) offline estimate for the prefix it covered."""
    meter = BudgetMeter(_budget(max_tokens=100_000))
    seen: list[tuple[int, int]] = []

    def step(messages: Any, schemas: Any) -> LLMReply:
        seen.append((estimate_input_tokens(messages, schemas), meter.remaining().tokens))
        return LLMReply(tool_calls=[tool_call("echo", {})], tokens_in=50, tokens_out=10)

    loop, llm = _loop([step, step, calls("submit")], meter)
    loop.run("sys", [], ["echo"])
    full_2, left_2 = seen[1]
    # call 2: 50 reported for the first prompt + the estimate of the 2 added messages
    assert llm.max_tokens[1] is not None and llm.max_tokens[1] > left_2 - full_2


def test_residual_overshoot_is_recorded_on_the_meter_and_its_parents() -> None:
    root = BudgetMeter(_budget(max_tokens=100_000))
    sub = root.carve(_cap(_first_prompt_estimate() + 300, 10, 60.0))
    # a backend that ignores max_tokens and the estimate: 1000 tokens are charged anyway
    loop, llm = _loop([calls("echo", tokens=500)], sub)
    llm.honour_max_tokens = False
    assert loop.run("sys", [], ["echo"]).stopped_by == "budget"
    spent = sub.usage.tokens_in + sub.usage.tokens_out
    assert spent == 1000 and len(llm.calls) == 1
    assert sub.token_overshoot == spent - sub.budget.max_tokens  # never hidden
    assert root.token_overshoot == 0  # the root's own cap was not exceeded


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


def _cap(tokens: int, calls: int, wall: float, retests: int = 1) -> Allowance:
    return Allowance(max_tokens=tokens, max_tool_calls=calls, max_wall_s=wall,
                     max_retest_calls=retests)


def test_carve_enforces_its_own_cap_and_charges_the_parent() -> None:
    parent = BudgetMeter(_budget(max_tokens=1000, max_tool_calls=10, max_wall_s=100.0,
                                 max_retest_calls=5))
    child = parent.carve(Budget(max_tokens=500, max_tool_calls=5, max_wall_s=50.0,
                                max_retest_calls=2))
    assert child.budget == _cap(500, 5, 50.0, 2) and child.parent is parent
    child.charge(Usage(tool_calls=5, tokens_in=100))
    assert child.exhausted and not parent.exhausted
    assert parent.usage.tool_calls == 5 and parent.usage.tokens_in == 100
    with pytest.raises(BudgetExhausted):
        child.require(tool_calls=1)
    parent.require(tool_calls=5)  # the parent still has room


def test_carved_meter_is_limited_by_what_the_parent_has_left() -> None:
    parent = BudgetMeter(_budget(max_tool_calls=10))
    child = parent.carve(_cap(100, 10, 60.0))
    parent.charge(Usage(tool_calls=9))  # spent on the parent itself
    assert child.remaining().tool_calls == 1
    child.charge(Usage(tool_calls=1))
    assert child.exhausted and parent.exhausted


def test_carves_never_sum_past_the_parent() -> None:
    parent = BudgetMeter(_budget(max_tokens=1000, max_tool_calls=10, max_wall_s=100.0))
    parent.carve(_cap(600, 6, 60.0))
    with pytest.raises(BudgetExhausted, match="unallocated"):
        parent.carve(_cap(500, 1, 1.0))  # 600 + 500 tokens > 1000
    parent.charge(Usage(tool_calls=3))  # direct spending also shrinks what can be carved
    with pytest.raises(BudgetExhausted):
        parent.carve(_cap(1, 2, 1.0))  # 6 carved + 3 spent + 2 > 10
    parent.carve(_cap(400, 1, 40.0))  # exactly what is left still fits


def test_loop_on_a_carved_meter_stops_at_the_sub_cap() -> None:
    root = BudgetMeter(_budget(max_tool_calls=10))
    sub = root.carve(_cap(10_000, 3, 600.0))
    loop, _ = _loop([calls("echo")] * 5, sub)
    assert loop.run("sys", [], ["echo"]).stopped_by == "budget"
    assert sub.usage.tool_calls == 3 and root.usage.tool_calls == 3


# --------------------------------------------------------------------------- #
# split: ranker reserve + N samples (spec "Samples share one budget")
# --------------------------------------------------------------------------- #


def test_split_gives_each_sample_exactly_one_nth_and_the_leftover_to_the_ranker() -> None:
    root = BudgetMeter(_budget(max_tokens=1001, max_tool_calls=31, max_wall_s=90.0,
                               max_retest_calls=5))
    ranker, samples = root.split(_cap(0, 10, 30.0, 1), 3)
    assert len(samples) == 3 and all(s.parent is root for s in [ranker, *samples])
    # remainder: 1001 tokens, 21 calls, 60 s, 4 retests -> 333/7/20/1 each
    assert {s.budget for s in samples} == {_cap(333, 7, samples[0].budget.max_wall_s, 1)}
    assert samples[0].budget.max_wall_s == pytest.approx(20.0)
    assert ranker.budget.max_tokens == 0 + 1001 - 999  # rounding leftover -> ranker
    assert ranker.budget.max_tool_calls == 10 and ranker.budget.max_retest_calls == 1 + 1
    total = sum((m.budget for m in [ranker, *samples]), start=ZERO)
    assert (total.max_tokens, total.max_tool_calls, total.max_retest_calls) == (1001, 31, 5)
    assert total.max_wall_s <= 90.0 and total.max_wall_s == pytest.approx(90.0)


def test_samples_share_one_budget_end_to_end() -> None:
    """Scenario "Samples share one budget": split, run every sample loop to its cap,
    charge the ranker fully, and check the reported totals."""
    budget = _budget(max_tokens=30_000, max_tool_calls=20, max_wall_s=600.0,
                     max_retest_calls=4)
    root = BudgetMeter(budget)
    ranker, samples = root.split(_cap(0, 8, 120.0, 1), 3)
    for i, sample in enumerate(samples):  # each sample loops until its own cap stops it
        loop, _ = _loop([calls("echo", tokens=10)] * 20, sample, agent=f"sample-{i}")
        assert loop.run("sys", [], ["echo"]).stopped_by == "budget"
        assert sample.usage.tool_calls == sample.budget.max_tool_calls == 4
        assert sample.usage.within(budget)
    rb = ranker.budget  # the samples could not eat into the reserve
    assert ranker.remaining().as_allowance() == rb
    ranker.require(tool_calls=rb.max_tool_calls, retest_calls=rb.max_retest_calls)
    ranker.charge(Usage(tool_calls=rb.max_tool_calls, retest_calls=rb.max_retest_calls,
                        wall_s=rb.max_wall_s))
    with pytest.raises(BudgetExhausted):
        ranker.require(tool_calls=1)
    parts = [ranker, *samples]
    summed = sum((m.usage for m in parts), start=Usage())
    assert root.usage == summed  # the reported usage is the samples' plus the ranker's
    assert root.usage.within(budget)  # and never exceeds the case budget
    assert root.usage.tool_calls == budget.max_tool_calls  # every cap was usable


def test_split_refuses_after_any_charge_or_carve() -> None:
    charged = BudgetMeter(_budget())
    charged.charge(Usage(tokens_in=1))
    with pytest.raises(ValueError, match="already"):
        charged.split(_cap(0, 1, 1.0), 2)
    carved = BudgetMeter(_budget())
    carved.carve(_cap(1, 1, 1.0))
    with pytest.raises(ValueError, match="already"):
        carved.split(_cap(0, 1, 1.0), 2)
    once = BudgetMeter(_budget())
    once.split(_cap(0, 1, 1.0), 2)
    with pytest.raises(ValueError, match="already"):  # split is not repeatable either
        once.split(_cap(0, 1, 1.0), 2)


def test_split_refuses_a_reserve_or_n_that_does_not_fit() -> None:
    meter = BudgetMeter(_budget(max_tokens=100, max_tool_calls=10, max_wall_s=60.0,
                                max_retest_calls=1))
    with pytest.raises(ValueError, match="does not fit"):
        meter.split(_cap(0, 11, 1.0), 2)
    with pytest.raises(ValueError, match="does not fit"):
        meter.split(_cap(0, 1, 1.0, retests=2), 2)
    with pytest.raises(ValueError, match="too small"):
        meter.split(_cap(0, 8, 1.0), 3)  # 2 calls left for 3 samples
    with pytest.raises(ValueError, match="at least 1"):
        meter.split(_cap(0, 1, 1.0), 0)
    assert meter._allocated == ZERO  # a refused split hands nothing out


def test_split_wall_shares_never_round_past_the_parent() -> None:
    for wall, n in ((1.0, 3), (0.7, 7), (1e-3, 9), (1800.0, 11)):
        meter = BudgetMeter(_budget(max_tool_calls=100, max_wall_s=wall, max_retest_calls=0))
        ranker, samples = meter.split(_cap(0, 1, 0.0, retests=0), n)
        assert sum(s.budget.max_wall_s for s in samples) <= wall
        assert ranker.budget.max_wall_s + sum(s.budget.max_wall_s for s in samples) <= (
            wall * (1 + 1e-12))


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


# --------------------------------------------------------------------------- #
# M1 fix 8: loop robustness
# --------------------------------------------------------------------------- #


def _all_call_ids(messages: list[dict]) -> list[str]:
    return [tc["id"] for m in messages for tc in m.get("tool_calls") or ()]


def test_call_ids_stay_unique_across_runs_in_a_shared_history() -> None:
    no_ids = LLMReply(tool_calls=[tool_call("echo"), tool_call("echo")])
    loop, _ = _loop([no_ids, calls("done"), no_ids, calls("submit")],
                    None, exit_tool("done"))
    first = loop.run("sys", [], ["echo"], exit_tools=("done",))
    second = loop.run("sys", first.messages, ["echo"])  # the next phase continues it
    ids = _all_call_ids(second.messages)
    assert len(ids) == 6 and len(set(ids)) == 6
    # a fresh loop (e.g. the next role) continuing that history does not reuse an id
    clash = LLMReply(tool_calls=[tool_call("echo", id=ids[0]), tool_call("echo")])
    other, _ = _loop([clash, calls("submit")])
    ids3 = _all_call_ids(other.run("sys", second.messages, ["echo"]).messages)
    assert len(ids3) == len(set(ids3)) == 9


def test_a_backend_exception_stops_the_run_with_error_and_its_type_only() -> None:
    def failing(_m: Any, _s: Any) -> LLMReply:
        raise ConnectionError("upstream said: sk-SECRET prompt text")

    tracer = RecordingTracer()
    meter = BudgetMeter(_budget())
    loop = BlueLoop(FakeLLM([calls("echo"), failing]), [echo_tool(), exit_tool()], meter,
                    tracer)
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "error" and out.reason == "model call failed: ConnectionError"
    assert "SECRET" not in repr(out)
    assert meter.usage.llm_calls == 2 and meter.usage.tool_calls == 1
    assert tracer.spans[-1]["kind"] == "llm" and tracer.spans[-1]["error"] == "ConnectionError"


def test_an_exhausted_fake_script_still_propagates() -> None:
    loop, _ = _loop([calls("echo")])
    with pytest.raises(FakeLLMExhausted):
        loop.run("sys", [], ["echo"])


def test_each_model_call_gets_the_wall_time_left_as_its_timeout() -> None:
    clock = FakeClock()
    meter = BudgetMeter(_budget(max_wall_s=100.0), clock=clock)

    def slow(_a: object) -> str:
        clock.advance(30.0)
        return "ok"

    slow_tool = BlueTool("slow", "other", "", NoArgs, slow)
    loop, llm = _loop([calls("slow"), calls("slow"), calls("submit")], meter, slow_tool)
    assert loop.run("sys", [], ["slow"]).stopped_by == "submit"
    assert llm.timeouts == [100.0, 70.0, 40.0]


def test_calls_after_an_exit_or_budget_stop_say_why_they_did_not_run() -> None:
    loop, _ = _loop([LLMReply(tool_calls=[tool_call("done"), tool_call("echo")])], None,
                    exit_tool("done"))
    out = loop.run("sys", [], ["echo"], exit_tools=("done",))
    assert out.stopped_by == "phase_exit"
    assert _tool_texts(out.messages)[-1] == "not executed: this phase ended when done succeeded"
    loop, _ = _loop([LLMReply(tool_calls=[tool_call("submit"), tool_call("echo")])])
    out = loop.run("sys", [], ["echo"])
    assert _tool_texts(out.messages)[-1] == "not executed: the run ended when submit succeeded"
    meter = BudgetMeter(_budget(max_tool_calls=1))
    loop, _ = _loop([LLMReply(tool_calls=[tool_call("echo")] * 3)], meter)
    texts = _tool_texts(loop.run("sys", [], ["echo"]).messages)
    assert texts[1] == texts[2] == "not executed: tool-call budget exhausted"


# --------------------------------------------------------------------------- #
# M1 fix 9: the nudge names submit; a trailing JSON object is the submission
# --------------------------------------------------------------------------- #


def test_nudge_tells_the_model_to_call_submit() -> None:
    assert "calling submit" in NUDGE and "plain reply does not end the run" in NUDGE
    assert "calling done" in nudge(["done"]) and "submit" not in nudge(["done"])
    loop, llm = _loop([say("a"), calls("submit")])
    loop.run("sys", [], ["echo"])
    assert llm.calls[1][0][-1] == {"role": "user", "content": NUDGE}


@pytest.mark.parametrize("text", [
    '{"text": "fixed"}',
    'All done.\n{"text": "fixed"}',
    'All done.\n```json\n{"text": "fixed"}\n```\n',
    'I considered {"not": "this"} first.\n{"text": "fixed"}  ',
])
def test_trailing_json_object_is_parsed(text: str) -> None:
    assert trailing_json_object(text) == {"text": "fixed"}


@pytest.mark.parametrize("text", [
    "", "no json here", '{"text": "fixed"} and then more words', "[1, 2]", '{"broken": }',
])
def test_no_trailing_json_object(text: str) -> None:
    assert trailing_json_object(text) is None


def test_a_trailing_json_reply_without_submit_is_submitted() -> None:
    loop, llm = _loop([say('Here is my report.\n{"text": "patched"}')])
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "submit" and out.exit_data == {"text": "patched"}
    assert len(llm.calls) == 1  # no nudge, no further model call
    assistant = out.messages[0]
    assert assistant["tool_calls"][0]["name"] == "submit"
    assert assistant["tool_calls"][0]["args"] == {"text": "patched"}


def test_the_fallback_applies_only_when_submit_is_an_exit_of_this_run() -> None:
    loop, _ = _loop([say('{"text": "x"}'), calls("done")], None, exit_tool("done"))
    out = loop.run("sys", [], ["echo"], exit_tools=("done",))
    assert out.stopped_by == "phase_exit"  # the JSON reply only earned a nudge
    assert out.messages[1] == {"role": "user", "content": nudge(["done"])}


def test_a_tools_fatal_exceptions_propagate_and_others_become_errors() -> None:
    """M1 fix 12: BlueTool.fatal lets a harness fault abort the run."""
    from dataclasses import replace

    fatal = replace(raising_tool("fatal"), fatal=(ZeroDivisionError,))
    loop, _ = _loop([calls("fatal")], None, fatal)
    with pytest.raises(ZeroDivisionError):
        loop.run("sys", [], ["fatal"])
    loop, _ = _loop([calls("boom"), calls("submit")], None, raising_tool())
    out = loop.run("sys", [], ["boom"])
    assert _tool_texts(out.messages)[0].startswith("error: boom failed: ZeroDivisionError")



def test_no_part_silently_gets_zero_retests() -> None:
    """QA-d: a carve or split part with 0 retests while the parent has some is refused."""
    meter = BudgetMeter(_budget(max_retest_calls=5))
    with pytest.raises(BudgetExhausted, match="0 retests"):
        meter.carve(_cap(10, 1, 1.0, retests=0))
    with pytest.raises(ValueError, match="at least one"):
        meter.split(_cap(0, 1, 1.0, retests=4), 3)  # 1 left for 3 samples
    with pytest.raises(ValueError, match="at least one"):
        BudgetMeter(_budget(max_retest_calls=3)).split(_cap(0, 1, 1.0, retests=0), 3)
    # a meter with no retests (retest tool off) splits with zero retests everywhere
    off = BudgetMeter(_budget(max_retest_calls=0))
    ranker, samples = off.split(_cap(0, 1, 1.0, retests=0), 3)
    assert {m.budget.max_retest_calls for m in [ranker, *samples]} == {0}



def test_fake_llm_honours_max_tokens_like_a_provider() -> None:
    llm = FakeLLM([calls("echo", tokens=500), calls("echo", tokens=500)])
    assert llm.complete([], [], max_tokens=40).tokens_out == 40
    assert llm.complete([], []).tokens_out == 500  # no cap given: unchanged



def test_a_malformed_tool_call_gets_an_error_not_a_nudge() -> None:
    """QA-n: a call whose arguments the provider could not parse is answered with an
    error naming the tool and the problem; it counts as a tool call and is no
    'no tool' reply."""
    bad = LLMReply(tool_calls=[{"id": "c1", "name": "echo", "args": {},
                                "error": "Expecting value: line 1"}])
    seen: list[str] = []
    meter = BudgetMeter(_budget())
    loop, llm = _loop([bad, calls("submit")], meter, seen=seen)
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "submit" and seen == []  # the tool never ran
    first = _tool_texts(out.messages)[0]
    assert "'echo' call could not be parsed (Expecting value: line 1)" in first
    assert NUDGE not in [m.get("content") for m in out.messages]
    assert meter.usage.tool_calls == 2



# --------------------------------------------------------------------------- #
# M1-fix2 N0: max_tokens never exceeds the model's own output maximum
# --------------------------------------------------------------------------- #


def test_max_tokens_is_clamped_to_the_model_output_maximum() -> None:
    from ares.blue.loop import MIN_OUTPUT_TOKENS

    meter = BudgetMeter(_budget(max_tokens=200_000))
    loop, llm = _loop([calls("echo"), calls("submit")], meter)
    llm.max_output_tokens = 8192
    assert loop.run("sys", [], ["echo"]).stopped_by == "submit"
    assert llm.max_tokens == [8192, 8192]  # not ~197k: a provider would answer 400
    assert MIN_OUTPUT_TOKENS == 256


def test_a_backend_without_an_output_maximum_gets_the_default() -> None:
    from ares.blue.loop import DEFAULT_MAX_OUTPUT_TOKENS, output_limit

    class Bare:
        model_name = "x"

    assert output_limit(Bare()) == DEFAULT_MAX_OUTPUT_TOKENS == 4096
    assert output_limit(FakeLLM([])) is None  # scripted fakes are unbounded


def test_reply_room_below_the_floor_stops_with_budget() -> None:
    est = _first_prompt_estimate()
    meter = BudgetMeter(_budget(max_tokens=est + 255))
    loop, llm = _loop([], meter)
    out = loop.run("sys", [], ["echo"])
    assert out.stopped_by == "budget" and "minimum 256" in out.reason and llm.calls == []


def test_on_tool_output_sees_every_successful_output_with_its_data() -> None:
    seen: list[tuple[str, Any]] = []

    def data_tool() -> Any:
        from ares.blue.loop import ToolOutput

        return BlueTool("hits", "search", "returns data", NoArgs,
                        lambda _a: ToolOutput(text="2 hits", data=({"path": "a", "line": 1},)))

    loop = BlueLoop(FakeLLM([calls("hits", "boom"), calls("submit")]),
                    [data_tool(), raising_tool(), exit_tool()], BudgetMeter(_budget()),
                    on_tool_output=lambda name, out: seen.append((name, out.data)))
    assert loop.run("sys", [], ["hits", "boom"]).stopped_by == "submit"
    assert seen == [("hits", ({"path": "a", "line": 1},)), ("submit", {"text": ""})]


def test_split_refuses_a_ranker_reserve_it_cannot_run_on() -> None:
    """QA round-3 nit: a ranker that runs builds/tests needs tool calls and wall time."""
    with pytest.raises(ValueError, match="no tool calls or no wall time"):
        BudgetMeter(_budget()).split(_cap(0, 0, 30.0), 3, ranker_runs=True)
    with pytest.raises(ValueError, match="no tool calls or no wall time"):
        BudgetMeter(_budget()).split(_cap(0, 10, 0.0), 3, ranker_runs=True)
    ranker, _ = BudgetMeter(_budget()).split(_cap(0, 10, 30.0), 3, ranker_runs=True)
    assert ranker.budget.max_tool_calls >= 10
    BudgetMeter(_budget()).split(_cap(0, 0, 0.0), 3)  # without ranker_runs: allowed
