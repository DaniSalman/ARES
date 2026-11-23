"""QA (M1): BlueLoop, BudgetMeter and the ToolContext they share (cross-module).

Tests marked ``xfail(strict=True, reason="QA-<n>")`` demonstrate a reported bug.
Ported to the M1 APIs: ``carve(fraction)`` became ``carve(budget)``/``split``
(M1-fix 5), and a loop on another meter or tracer than its tools' context is
refused (M1-fix 7).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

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

from ares.blue.config import RankerReserve
from ares.blue.loop import Allowance, BlueLoop, BudgetMeter, FakeLLM, LLMReply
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


def test_control_split_shares_for_the_sample_arm() -> None:
    """The default ranker reserve, sample_n 3: every sample gets a share of everything."""
    case = _budget(max_tool_calls=100, max_wall_s=1800.0)
    _ranker, samples = BudgetMeter(case).split(RankerReserve().allowance(case, 3), 3)
    assert all(s.remaining().tool_calls > 0 and s.remaining().tokens > 0 for s in samples)


@pytest.mark.xfail(strict=True, reason="QA-d: split floors a part's retest share to 0 "
                   "silently while the parent has retests")
def test_split_never_silently_gives_a_part_zero_retests() -> None:
    case = _budget()  # 5 retests
    ranker, samples = BudgetMeter(case).split(RankerReserve().allowance(case, 3), 3)
    assert ranker.remaining().retest_calls >= 1
    assert all(s.remaining().retest_calls >= 1 for s in samples)
    tight = _budget(max_retest_calls=2)  # cannot give 3 samples + a ranker one each
    with pytest.raises(ValueError, match="retest"):
        BudgetMeter(tight).split(RankerReserve().allowance(tight, 3), 3)


# --------------------------------------------------------------------------- #
# QA-e: ToolContext and BlueLoop can hold different meters / tracers
# --------------------------------------------------------------------------- #


def _sample_ctx(ctx: Any, sub: BudgetMeter) -> Any:
    return replace(ctx, meter=sub)


def test_retest_cap_follows_the_loop_meter(tmp_path: Path) -> None:
    """QA-e (fixed by M1-fix 7): a loop on another meter than its tools is refused; a
    sample runs on its own context, whose tools charge the sample's meter."""
    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n"}, tools=BASE_TOOLS | {"retest"})
    sub = ctx.meter.carve(Allowance(max_tokens=2_500, max_tool_calls=12, max_wall_s=150.0,
                                    max_retest_calls=1))  # one sample's share: 1 retest
    runner = FakeRetest()
    script = [calls("retest"), calls("retest"), calls(SUBMIT)]
    with pytest.raises(ValueError, match="different meter"):
        BlueLoop(FakeLLM(script), toolkit(ctx, runner), sub)
    sctx = _sample_ctx(ctx, sub)
    out = BlueLoop.for_context(FakeLLM(script), sctx, toolkit(sctx, runner)).run(
        "sys", [], ["retest"])
    results = [m["content"] for m in out.messages if m["role"] == "tool"][:2]
    assert results == ["not_reproduced", REFUSED]
    assert sub.usage.retest_calls == 1


def test_shell_timeout_follows_the_loop_meter(tmp_path: Path) -> None:
    sb = FakeSandbox()
    ctx = make_ctx(tmp_path, {"app.py": ""}, sandbox=sb)  # root: 600 s of wall time
    sub = BudgetMeter(_budget(max_wall_s=10.0), parent=ctx.meter)
    script = [calls(("shell", {"cmd": "sleep 100", "timeout": 100})), calls(SUBMIT)]
    with pytest.raises(ValueError, match="different meter"):
        BlueLoop(FakeLLM(script), toolkit(ctx), sub)
    sctx = _sample_ctx(ctx, sub)
    BlueLoop.for_context(FakeLLM(script), sctx, toolkit(sctx)).run("sys", [], ["shell"])
    assert sb.calls[0][1] <= 10.0


def test_raw_read_step_follows_the_loop_tracer(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path, {"app.py": "# c\nx = 1\n"}, policy="stripped-first")
    tracer = RecordingTracer()  # ctx.tracer stays the default NullTracer
    script = [calls(("read", {"path": "app.py", "view": "raw"})), calls(SUBMIT)]
    with pytest.raises(ValueError, match="different meter or tracer"):
        BlueLoop(FakeLLM(script), toolkit(ctx), ctx.meter, tracer)
    ctx.tracer = tracer  # the context owns the tracer; the loop takes it from there
    BlueLoop.for_context(FakeLLM(script), ctx, toolkit(ctx)).run("sys", [], ["read"])
    read_step = next(s["step"] for s in tracer.spans if s.get("tool") == "read")
    assert [r.step for r in ctx.counters.raw_reads] == [read_step]


# --------------------------------------------------------------------------- #
# QA-g: the final reply can overshoot the token budget
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA-g: tokens are checked only before a model call and "
                   "the backend gets no output cap, so one reply overshoots the case budget")
def test_summed_usage_stays_within_the_case_token_budget() -> None:
    """Ported: three samples split one 1000-token budget; each model wants a 600-token
    answer. The provider counts input tokens no higher than the loop's estimate (an
    upper bound) and honours the max_tokens it is sent, as real providers do."""
    from ares.blue.loop import estimate_input_tokens

    root = BudgetMeter(_budget(max_tokens=1_000))
    _ranker, subs = root.split(Allowance(max_tokens=0, max_tool_calls=1, max_wall_s=0.0), 3)
    for sub in subs:
        def long_answer(messages: Any, schemas: Any) -> LLMReply:
            return LLMReply(text="long answer", tokens_out=600,
                            tokens_in=estimate_input_tokens(messages, schemas))

        llm = FakeLLM([long_answer] * 3)
        out = BlueLoop(llm, [echo_tool(), exit_tool()], sub).run("sys", [], ["echo"])
        assert out.stopped_by in ("budget", "no_tool")
    assert root.usage.within(root.budget)  # spec: "the total never exceeds the case budget"


# --------------------------------------------------------------------------- #
# QA-h: generated tool-call ids restart at call_1 on every run()
# --------------------------------------------------------------------------- #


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
