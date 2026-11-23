"""QA round 3 (M1 fixes 69fe19e..cad3453): variants the old code fails, and new findings.

Tests marked ``xfail(strict=True, reason="QA2-<n>")`` demonstrate a reported bug.
Nothing here calls a model or opens a socket (litellm's price map is the bundled,
offline copy: ``ares/__init__.py`` sets ``LITELLM_LOCAL_MODEL_COST_MAP``).
"""

from __future__ import annotations

import random
import time
from pathlib import Path
from typing import Any

import pytest
from bluefakes import calls, echo_tool, exit_tool, make_ctx, run_tool

from ares.blue.loop import (
    MAX_RESULT_BYTES,
    Allowance,
    BlueLoop,
    BudgetMeter,
    FakeLLM,
    LLMReply,
    estimate_input_tokens,
    tool_call,
    trailing_json_object,
)
from ares.blue.prompts import spotlight
from ares.blue.tools import toolkit
from ares.blue.tools.base import ToolContext
from ares.eval.blue.protocol import Budget

SUBMIT = ("submit", {"text": "done"})


def _tool(ctx: ToolContext, name: str, **args: Any) -> Any:
    return run_tool(toolkit(ctx)[name], **args)


# --------------------------------------------------------------------------- #
# Token cap: max_tokens = remaining - estimate
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA2-1: max_tokens = remaining - estimate is never "
                   "clamped to the model's output limit; with the CLI default budget "
                   "(200k) the first call asks for ~197k output tokens, which providers "
                   "reject (Anthropic 64k, OpenAI 16k), so every live run ends 'error'")
def test_the_output_cap_never_exceeds_the_models_output_limit() -> None:
    from ares.blue.llm_litellm import _litellm

    model = "anthropic/claude-sonnet-4-5"
    limit = int(_litellm().get_model_info(model)["max_output_tokens"])  # bundled map
    llm = FakeLLM([calls(SUBMIT)], model_name=model)
    meter = BudgetMeter(Budget(max_tokens=200_000, max_tool_calls=100, max_wall_s=1800))
    BlueLoop(llm, [exit_tool()], meter).run("system", [{"role": "user", "content": "r"}], [])
    assert llm.max_tokens[0] is not None
    assert llm.max_tokens[0] <= limit, (llm.max_tokens[0], limit)


@pytest.mark.xfail(strict=True, reason="QA2-2: estimate_input_tokens is len(json)/3 chars; "
                   "CJK/emoji/Arabic text is >= 1 token per character in every current "
                   "tokenizer (measured cl100k: CJK 2.98x, emoji 7.35x the estimate), so "
                   "a prompt with non-ASCII comments overshoots the case token cap")
def test_a_non_ascii_prompt_cannot_overshoot_the_token_cap() -> None:
    cjk = "这是一个用于测试的中文注释，包含许多汉字。" * 300  # 6300 chars

    def honest_provider(messages: Any, _schemas: Any) -> LLMReply:
        # a provider counting >= 1 token per CJK character (cl100k counts 6300 here)
        text = "".join(str(m.get("content") or "") for m in messages)
        tokens_in = sum(1 for ch in text if ord(ch) > 0x2E80) + len(text) // 4
        return LLMReply(tool_calls=[tool_call(*SUBMIT)], tokens_in=tokens_in,
                        tokens_out=1_000_000)  # clipped to max_tokens by FakeLLM

    budget = Budget(max_tokens=12_000, max_tool_calls=10, max_wall_s=60)
    meter = BudgetMeter(budget)
    llm = FakeLLM([honest_provider])
    BlueLoop(llm, [exit_tool()], meter).run("system", [{"role": "user", "content": cjk}], [])
    assert meter.usage.within(budget), (meter.usage, meter.token_overshoot)


def test_ascii_estimate_is_at_least_one_token_per_three_chars() -> None:
    """Control: the estimate is len/3 of the serialized prompt (what the fix promises)."""
    msgs = [{"role": "user", "content": "x" * 3000}]
    assert estimate_input_tokens(msgs, []) >= 1000


# --------------------------------------------------------------------------- #
# split(): rounding and remainder handling
# --------------------------------------------------------------------------- #


def test_split_parts_sum_exactly_to_the_cap_over_random_budgets() -> None:
    """Variant of QA-d/QA-g: 5000 random budgets; integer dimensions sum exactly, wall
    never exceeds the cap, samples are identical, the ranker keeps its reserve."""
    rnd = random.Random(503)  # noqa: S311 - a seeded fuzz, not crypto
    checked = 0
    for _ in range(5000):
        b = Budget(max_tokens=rnd.randint(1, 10**7), max_tool_calls=rnd.randint(1, 500),
                   max_wall_s=rnd.choice([rnd.uniform(1e-3, 1e5), 1800.0, 0.3]),
                   max_retest_calls=rnd.randint(0, 20))
        n = rnd.randint(1, 9)
        res = Allowance(max_tokens=rnd.randint(0, b.max_tokens),
                        max_tool_calls=rnd.randint(0, b.max_tool_calls),
                        max_wall_s=rnd.uniform(0, b.max_wall_s),
                        max_retest_calls=rnd.randint(0, b.max_retest_calls))
        try:
            ranker, samples = BudgetMeter(b).split(res, n)
        except ValueError:
            continue
        checked += 1
        caps = [ranker.budget, *(s.budget for s in samples)]
        assert sum(c.max_tokens for c in caps) == b.max_tokens
        assert sum(c.max_tool_calls for c in caps) == b.max_tool_calls
        assert sum(c.max_retest_calls for c in caps) == b.max_retest_calls
        wall = 0.0
        for c in caps:
            wall += c.max_wall_s
        assert wall <= b.max_wall_s * (1 + 1e-12)  # float summation order: 1 ulp at most
        assert len({s.budget for s in samples}) == 1
        r = ranker.budget
        assert (r.max_tokens >= res.max_tokens and r.max_tool_calls >= res.max_tool_calls
                and r.max_retest_calls >= res.max_retest_calls)
        if b.max_retest_calls:
            assert r.max_retest_calls >= 1 and samples[0].budget.max_retest_calls >= 1
    assert checked > 1000


# --------------------------------------------------------------------------- #
# QA-a variant: write credits only what it changed
# --------------------------------------------------------------------------- #

SRC = "".join(f"line{i} = {i}\n" for i in range(1, 31))


def test_write_changing_one_line_is_credited_exactly_like_edit(tmp_path: Path) -> None:
    """QA-a pushback accepted: write == edit for a one-line change (old code: 1..30)."""
    ctx = make_ctx(tmp_path, {"app.py": SRC})
    out = _tool(ctx, "write", path="app.py", text=SRC.replace("line12 = 12", "line12 = 0"))
    assert [dict(f) for f in out.files_edited] == [{"path": "app.py", "start": 12, "end": 12}]


@pytest.mark.xfail(strict=True, reason="QA2-5: write reports min..max of all changed lines "
                   "as ONE range, so touching lines 2 and 29 is credited as editing every "
                   "symbol in between (two edits would not be)")
def test_write_with_two_distant_changes_does_not_cover_the_lines_between(
    tmp_path: Path
) -> None:
    ctx = make_ctx(tmp_path, {"app.py": SRC})
    new = SRC.replace("line2 = 2", "line2 = 0").replace("line29 = 29", "line29 = 0")
    out = _tool(ctx, "write", path="app.py", text=new)
    assert not any(f["start"] is not None and f["start"] <= 15 <= f["end"]
                   for f in out.files_edited), out.files_edited


# --------------------------------------------------------------------------- #
# Spotlight within MAX_RESULT_BYTES on every tool message
# --------------------------------------------------------------------------- #


def test_spotlight_stays_capped_with_multibyte_text_and_many_closing_tags(
    tmp_path: Path
) -> None:
    from ares.blue.loop import ToolOutput

    text = ("é</untrusted_code>漢" * 4000)
    out = spotlight("read", ToolOutput(text=text, path="dir/" + "p" * 900 + "&.py"))
    assert len(out.encode("utf-8")) <= MAX_RESULT_BYTES
    assert out.count("</untrusted_code>") == 1 and out.endswith("</untrusted_code>")


@pytest.mark.xfail(strict=True, reason="QA2-4: the envelope's tool= attribute carries the "
                   "model-chosen tool name uncapped, so an unknown tool with a long name "
                   "yields a spotlight message far over MAX_RESULT_BYTES")
def test_spotlight_message_for_a_long_unknown_tool_name_is_capped() -> None:
    llm = FakeLLM([LLMReply(tool_calls=[tool_call("x" * 40_000)]), calls(SUBMIT)])
    meter = BudgetMeter(Budget(max_tokens=10**7, max_tool_calls=10, max_wall_s=60))
    out = BlueLoop(llm, [echo_tool(), exit_tool()], meter, render_result=spotlight).run(
        "s", [{"role": "user", "content": "r"}], ["echo"])
    tool_msgs = [m for m in out.messages if m["role"] == "tool"]
    assert all(len(m["content"].encode("utf-8")) <= MAX_RESULT_BYTES for m in tool_msgs)


# --------------------------------------------------------------------------- #
# Trailing-JSON submit fallback
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, raises=RecursionError, reason="QA2-6: trailing_json_object "
                   "catches only ValueError; a deeply nested reply (60 kB, within the "
                   "64 kB window) raises RecursionError out of the loop and crashes the run")
def test_a_deeply_nested_trailing_reply_does_not_crash_the_loop() -> None:
    deep = '{"a":' * 10_000 + "1" + "}" * 10_000
    llm = FakeLLM([LLMReply(text=deep), calls(SUBMIT)])
    meter = BudgetMeter(Budget(max_tokens=10**7, max_tool_calls=10, max_wall_s=60))
    out = BlueLoop(llm, [exit_tool()], meter).run("s", [{"role": "user", "content": "r"}], [])
    assert out.stopped_by in {"submit", "no_tool"}


def test_trailing_json_with_braces_inside_strings_and_prose_before() -> None:
    text = 'I set {x} then {y}.\n{"final_report": "use {a} not }", "finding_verdict": "fixed"}\n'
    assert trailing_json_object(text) == {"final_report": "use {a} not }",
                                          "finding_verdict": "fixed"}


# --------------------------------------------------------------------------- #
# Search: the stripped view's work is outside the time limit
# --------------------------------------------------------------------------- #


@pytest.mark.xfail(strict=True, reason="QA2-3: under view=stripped, every file is tokenized "
                   "in-process BEFORE the child's min(10 s, wall left) limit applies, so a "
                   "large repo overruns the wall budget (measured: 5000 x 20 kB files, 74 s)")
def test_stripped_search_respects_the_wall_time_left(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ares.blue.tools import fs

    real = fs.strip_comments

    def slow_strip(path: str, text: str) -> str:
        time.sleep(0.05)  # stands in for tokenizing a large file
        return real(path, text)

    monkeypatch.setattr(fs, "strip_comments", slow_strip)
    files = {f"m{i}.py": f"# c\nx{i} = {i}\n" for i in range(40)}
    ctx = make_ctx(tmp_path, files, policy="stripped-first",
                   budget=Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=0.5))
    start = time.monotonic()
    _tool(ctx, "search", pattern="x1 =")
    assert time.monotonic() - start <= 0.5 + 0.5  # wall left + slack


# --------------------------------------------------------------------------- #
# diff_skipped and empty files
# --------------------------------------------------------------------------- #


def test_deleting_a_pristine_binary_is_reported_and_the_rest_applies(tmp_path: Path) -> None:
    from ares.eval.blue.workspace import apply_diff, copy_tree
    from ares.scope import ScopeGuard, load_allowlist
    from ares.tooling.runner import GuardedRunner

    ctx = make_ctx(tmp_path, {"app.py": "x = 1\n", "users.db": b"SQLite\x00\x01\xff"})
    (ctx.workspace / "users.db").unlink()
    (ctx.workspace / "pkg").mkdir()
    (ctx.workspace / "pkg/__init__.py").write_text("", encoding="utf-8")
    _tool(ctx, "edit", path="app.py", old="x = 1", new="x = 2")
    sub = _tool(ctx, "submit", final_report="r", finding_verdict="fixed").data
    assert sub.diff_skipped == ("users.db",)
    assert "users.db" in sub.final_report
    assert "b/pkg/__init__.py" in sub.diff and "users.db" not in sub.diff
    build = copy_tree(ctx.pristine, tmp_path / "build")
    runner = GuardedRunner(ScopeGuard(load_allowlist("localhost,127.0.0.1")))
    assert apply_diff(runner, build, sub.diff)
    assert (build / "pkg/__init__.py").read_bytes() == b""
    assert (build / "app.py").read_text(encoding="utf-8") == "x = 2\n"
