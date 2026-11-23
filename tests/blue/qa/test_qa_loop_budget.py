"""QA (M1): BlueLoop, BudgetMeter and the ToolContext they share.

Tests marked ``xfail(strict=True, reason="QA-<n>")`` demonstrate a reported bug.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from bluefakes import (
    FakeRetest,
    FakeSandbox,
    RecordingTracer,
    calls,
    echo_tool,
    exit_tool,
    make_ctx,
)

from ares.blue.loop import BlueLoop, BudgetMeter, FakeLLM, LLMReply
from ares.blue.tools import toolkit
from ares.blue.tools.retest import REFUSED
from ares.eval.blue.protocol import BASE_TOOLS, Budget

SUBMIT = ("submit", {"final_report": "r", "finding_verdict": "fixed"})


def _budget(**over: float) -> Budget:
    fields = {"max_tokens": 10_000, "max_tool_calls": 50, "max_wall_s": 600.0,
              "max_retest_calls": 5}
    fields.update(over)
    return Budget(**fields)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# QA-d: carve() floors the retest cap to zero
# --------------------------------------------------------------------------- #


def test_control_carve_shares_for_the_sample_arm() -> None:
    """ranker_reserve 0.10, sample_n 3: each sample gets 1 of the 5 retests (passes today)."""
    root = BudgetMeter(_budget())
    assert root.carve((1 - 0.10) / 3).remaining().retest_calls == 1


@pytest.mark.xfail(strict=True, reason="QA-d: carve(0.10) with max_retest_calls=5 gives the "
                   "sub-meter 0 retests, silently (tokens/calls/wall raise instead)")
def test_a_small_carve_keeps_access_to_the_retest_pool() -> None:
    root = BudgetMeter(_budget())
    sub = root.carve(0.10)  # e.g. a ranker reserve carved as a sub-meter
    assert sub.remaining().retest_calls > 0


# --------------------------------------------------------------------------- #
# QA-e: ToolContext and BlueLoop can hold different meters / tracers
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA-e: retest checks and charges ctx.meter, not the "
                   "loop's (carved) meter, so a sample can exceed its retest share")
def test_retest_cap_follows_the_loop_meter(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"}, tools=BASE_TOOLS | {"retest"})
    sub = ctx.meter.carve(0.25)  # one sample's share: 1 retest
    runner = FakeRetest()
    loop = BlueLoop(FakeLLM([calls("retest"), calls("retest"), calls(SUBMIT)]),
                    toolkit(ctx, runner), sub)
    out = loop.run("sys", [], ["retest"])
    results = [m["content"] for m in out.messages if m["role"] == "tool"][:2]
    assert results == ["not_reproduced", REFUSED]  # today: both ran
    assert sub.usage.retest_calls == 1


@pytest.mark.xfail(strict=True, reason="QA-e: shell clamps its timeout to ctx.meter's wall "
                   "time, not the loop's (carved) meter")
def test_shell_timeout_follows_the_loop_meter(tmp_path: Path) -> None:
    sb = FakeSandbox()
    ctx = make_ctx(tmp_path, {"app.py": ""}, sandbox=sb)  # root: 600 s of wall time
    sub = BudgetMeter(_budget(max_wall_s=10.0), parent=ctx.meter)
    BlueLoop(FakeLLM([calls(("shell", {"cmd": "sleep 100", "timeout": 100})), calls(SUBMIT)]),
             toolkit(ctx), sub).run("sys", [], ["shell"])
    assert sb.calls[0][1] <= 10.0  # today: 100


@pytest.mark.xfail(strict=True, reason="QA-e: raw reads take their step from ctx.tracer; with "
                   "the tracer given only to BlueLoop the step is -1")
def test_raw_read_step_follows_the_loop_tracer(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"app.py": "# c\nx = 1\n"}, policy="stripped-first")
    tracer = RecordingTracer()  # ctx.tracer stays the default NullTracer
    BlueLoop(FakeLLM([calls(("read", {"path": "app.py", "view": "raw"})), calls(SUBMIT)]),
             toolkit(ctx), ctx.meter, tracer).run("sys", [], ["read"])
    read_step = next(s["step"] for s in tracer.spans if s.get("tool") == "read")
    assert [r.step for r in ctx.counters.raw_reads] == [read_step]  # today: [-1]


# --------------------------------------------------------------------------- #
# QA-g: the final reply can overshoot the token budget
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA-g: tokens are checked only before a model call and "
                   "the backend gets no output cap, so one reply overshoots the case budget")
def test_summed_usage_stays_within_the_case_token_budget() -> None:
    root = BudgetMeter(_budget(max_tokens=1_000))
    subs = [root.carve(0.3) for _ in range(3)]  # three samples, as ares-blue-sample would
    for sub in subs:
        llm = FakeLLM([LLMReply(text="long answer", tokens_in=200, tokens_out=600)])
        out = BlueLoop(llm, [echo_tool(), exit_tool()], sub).run("sys", [], ["echo"])
        assert out.stopped_by == "budget"
    assert root.usage.within(root.budget)  # spec: "the total never exceeds the case budget"


# --------------------------------------------------------------------------- #
# QA-h: generated tool-call ids restart at call_1 on every run()
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA-h: ids restart at call_1 per run(), so a continued "
                   "conversation (next phase) holds duplicate tool_call ids")
def test_tool_call_ids_are_unique_across_continued_runs() -> None:
    meter = BudgetMeter(_budget())
    no_ids = LLMReply(tool_calls=[{"id": "", "name": "echo", "args": {}}])
    done = LLMReply(tool_calls=[{"id": "", "name": "submit", "args": {}}])
    loop = BlueLoop(FakeLLM([no_ids, done, no_ids, done]), [echo_tool(), exit_tool()], meter)
    first = loop.run("phase 1", [{"role": "user", "content": "go"}], ["echo"])
    second = loop.run("phase 2", first.messages, ["echo"])
    ids = [tc["id"] for m in second.messages if m["role"] == "assistant"
           for tc in m["tool_calls"]]
    assert len(ids) == 4 and len(set(ids)) == 4  # today: call_1, call_2, call_1, call_2


def test_control_provider_ids_are_kept_and_in_reply_duplicates_renamed() -> None:
    reply = LLMReply(tool_calls=[{"id": "a", "name": "echo", "args": {}},
                                 {"id": "a", "name": "echo", "args": {}}])
    llm = FakeLLM([reply, calls("submit")])
    out = BlueLoop(llm, [echo_tool(), exit_tool()], BudgetMeter(_budget())).run(
        "sys", [], ["echo"])
    first = out.messages[0]["tool_calls"]
    assert first[0]["id"] == "a" and first[1]["id"] not in ("", "a")
