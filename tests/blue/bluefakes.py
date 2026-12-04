"""Shared fakes for the Blue-agent tests: tiny tools, a scripted sandbox, a fake retest.

Nothing here runs a model, opens a socket or executes a shell command on the host.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from ares.blue.loop import BlueTool, BudgetMeter, LLMReply, ToolError, ToolOutput, tool_call
from ares.blue.tools.base import ToolContext
from ares.eval.blue.protocol import BASE_TOOLS, Budget, ProtectedPath, RemediationTask, Usage
from ares.eval.blue.workspace import copy_tree
from ares.tooling.runner import ToolResult

REPO = Path(__file__).resolve().parents[2]
LAB011 = REPO / "labs/owasp/tier-2-real-library-fixtures/011-path-to-regexp-redos"

# Lab 011's arm-run protection: dependency keys unlocked in package.json
# (BlueCase.task_protected_paths builds these from tamper_exempt); tests and PoC locked.
PROTECTED_011 = (
    ProtectedPath(path="tests"),
    ProtectedPath(path="poc.sh"),
    ProtectedPath(path="package.json", writable_keys=("dependencies", "devDependencies")),
)


def lab011_package_json() -> str:
    """Lab 011's real ``src/package.json`` plus a ``scripts`` section (lab-011 style)."""
    pkg = json.loads((LAB011 / "src/package.json").read_text(encoding="utf-8"))
    pkg["scripts"] = {"test": "node test/run.js"}
    return json.dumps(pkg, indent=2) + "\n"


class TextArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = ""


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def echo_tool(name: str = "echo", kind: str = "other", calls: list[str] | None = None) -> BlueTool:
    """A tool that returns its ``text`` argument and records the call."""
    seen = calls if calls is not None else []

    def fn(a: TextArgs) -> ToolOutput:
        seen.append(a.text)
        return ToolOutput(text=f"echo:{a.text}")

    return BlueTool(name, kind, "echo the text", TextArgs, fn)  # type: ignore[arg-type]


def exit_tool(name: str = "submit", fail_first: int = 0) -> BlueTool:
    """An exit tool; it refuses the first ``fail_first`` calls with a ToolError."""
    state = {"n": 0}

    def fn(a: TextArgs) -> ToolOutput:
        state["n"] += 1
        if state["n"] <= fail_first:
            raise ToolError("not yet")
        return ToolOutput(text="done", data={"text": a.text})

    return BlueTool(name, "submit", "end the run", TextArgs, fn)


def raising_tool(name: str = "boom") -> BlueTool:
    def fn(_a: NoArgs) -> ToolOutput:
        raise ZeroDivisionError("kaboom")

    return BlueTool(name, "other", "always crashes", NoArgs, fn)


def big_tool(name: str = "big", size: int = 40_000) -> BlueTool:
    return BlueTool(name, "other", "returns a big result", NoArgs,
                    lambda _a: ToolOutput(text="x" * size))


def calls(*names_args: tuple[str, dict[str, Any]] | str, tokens: int = 10) -> LLMReply:
    """An LLM reply calling the given tools (``"name"`` or ``("name", args)``)."""
    tcs = [tool_call(x) if isinstance(x, str) else tool_call(x[0], x[1]) for x in names_args]
    return LLMReply(tool_calls=tcs, tokens_in=tokens, tokens_out=tokens)


def say(text: str = "thinking", tokens: int = 10) -> LLMReply:
    """An LLM reply with no tool call."""
    return LLMReply(text=text, tokens_in=tokens, tokens_out=tokens)


class FakeClock:
    """A manual monotonic clock."""

    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


Handler = Callable[[str], tuple[int, str, str]]


@dataclass
class FakeSandbox:
    """A scripted :class:`~ares.eval.blue.sandbox.Sandbox`; never runs anything.

    ``handler(cmd)`` returns ``(rc, stdout, stderr)`` for a ``bash -lc cmd`` call and
    may append to ``logs`` (the sandbox's write-deny / egress log).
    """

    handler: Handler = lambda _cmd: (0, "", "")  # noqa: E731
    logs: list[str] = field(default_factory=list)
    calls: list[tuple[list[str], float]] = field(default_factory=list)
    timed_out: bool = False
    spec: Any = None  # a SandboxSpec; make_ctx fills in one matching the task

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        self.calls.append((list(argv), timeout))
        rc, out, err = self.handler(argv[-1])
        return ToolResult(list(argv), rc, out, err, timed_out=self.timed_out)

    def log_lines(self) -> Iterable[str]:
        return list(self.logs)

    def stop(self) -> None:
        pass


def make_ctx(
    root: Path,
    files: dict[str, str | bytes] | None = None,
    *,
    protected: Sequence[ProtectedPath] = (),
    tools: frozenset[str] = BASE_TOOLS,
    sandbox: Any = None,
    policy: str = "raw",
    budget: Budget | None = None,
    tracer: Any = None,
) -> ToolContext:
    """A run context: ``root/ws`` (the workspace) and ``root/pristine`` (its untouched copy)."""
    ws = root / "ws"
    ws.mkdir(parents=True)
    for rel, body in (files or {}).items():
        p = ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(body, bytes):
            p.write_bytes(body)
        else:
            p.write_text(body, encoding="utf-8")
    pristine = copy_tree(ws, root / "pristine")
    budget = budget or Budget(max_tokens=100_000, max_tool_calls=100, max_wall_s=600)
    task = RemediationTask(case_id="c1", workspace=ws, report="r", exposure="blind",
                           protected_paths=tuple(protected), tools=tools, budget=budget)
    kwargs: dict[str, Any] = {}
    if tracer is not None:
        kwargs["tracer"] = tracer
    if sandbox is not None and getattr(sandbox, "spec", "absent") is None:
        from ares.eval.blue.sandbox import SandboxSpec

        sandbox.spec = SandboxSpec(image="fake", workspace=ws, protected=tuple(protected))
    return ToolContext(workspace=ws, pristine=pristine, task=task, meter=BudgetMeter(budget),
                       sandbox=sandbox, comment_policy=policy, **kwargs)  # type: ignore[arg-type]


def tool_named(tools: Iterable[BlueTool], name: str) -> BlueTool:
    return next(t for t in tools if t.name == name)


def run_tool(tool: BlueTool, **args: Any) -> ToolOutput:
    """Validate ``args`` and run the tool as the loop would (errors propagate)."""
    return tool.invoke(tool.parse(args))


class FakeRetest:
    """Stands in for :class:`ares.eval.blue.retest.RetestTool` (same cap and usage rules).

    It "runs" :data:`PAYLOAD` internally and never returns it; ``outcome`` may
    override what a call does (return a value or raise).
    """

    PAYLOAD = "GET /docs/2 X-User: alice ' OR 1=1 -- SECRET-bob"

    def __init__(self, verdicts: Sequence[str] = ("not_reproduced",), cap: int = 5,
                 outcome: Callable[[], Any] | None = None) -> None:
        self.verdicts, self.cap, self.outcome = list(verdicts), cap, outcome
        self.attempts = self.executed = 0
        self.ran: list[str] = []
        self.timeouts: list[float | None] = []

    @property
    def usage(self) -> Usage:
        return Usage(tool_calls=self.attempts, retest_calls=self.executed)

    def __call__(self, workspace: Path, *, timeout: float | None = None) -> Any:
        from ares.eval.blue.retest import RetestRefusedError

        self.timeouts.append(timeout)
        self.attempts += 1
        if self.executed >= self.cap:
            raise RetestRefusedError(f"retest cap reached ({self.cap} calls)")
        self.executed += 1
        self.ran.append(f"curl -H '{self.PAYLOAD}' {workspace}")
        if self.outcome is not None:
            return self.outcome()
        return self.verdicts[min(self.executed, len(self.verdicts)) - 1]


class RecordingTracer:
    """A :class:`~ares.blue.loop.LoopTracer` that keeps every span's inputs and results."""

    def __init__(self) -> None:
        self.step = -1
        self.spans: list[dict[str, Any]] = []

    @contextmanager
    def llm_call(self, *, agent: str, model: str) -> Any:
        self.step += 1
        rec: dict[str, Any] = {"kind": "llm", "agent": agent, "model": model, "step": self.step}
        self.spans.append(rec)
        yield _Finisher(rec, ("reply", "error"))

    @contextmanager
    def tool_call(self, *, agent: str, tool: str, kind: str) -> Any:
        self.step += 1
        rec: dict[str, Any] = {"kind": "tool", "agent": agent, "tool": tool, "tool_kind": kind,
                               "step": self.step}
        self.spans.append(rec)
        yield _Finisher(rec, ("args", "output", "error"))


class _Finisher:
    def __init__(self, rec: dict[str, Any], names: tuple[str, ...]) -> None:
        self.rec, self.names = rec, names

    def finish(self, *values: Any) -> None:
        assert len(values) <= len(self.names)
        self.rec.update(zip(self.names, values, strict=False))


def blue_case(sinks: Sequence[dict[str, Any]], case_id: str = "c1") -> Any:
    """A minimal valid BlueCase with the given ground-truth sinks (localisation tests)."""
    from ares.eval.blue.cases import BlueCase

    return BlueCase.model_validate({
        "id": case_id, "base": "001", "corpus": "C-pub", "split": "dev",
        "source": "cases/c1/src", "report": {"blind": "b", "full": "f"},
        "ground_truth": {"sinks": list(sinks), "reference_fix": "cases/c1/fix.patch"},
        "oracles": {"poc": "p.py", "poc_variants": ["v.py"], "functional": {"GET /o": "t.py"},
                    "health": {}},
        "route_map": {"GET /o": {"file": "app.py", "symbol": "get"}},
        "protected_paths": ["package.json"],
    })
