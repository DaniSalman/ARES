"""Fakes for the v2 tool tests: a scripted sandbox that counts what it ran, a clock it
advances, and a rig that wires the guarded and no-op-guarded tools over the frozen ones.

Nothing here runs a model, opens a socket or executes anything on the host.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bluefakes import FakeClock, make_ctx

from ares.blue.loop import BlueTool, ToolError
from ares.blue.tools.base import ToolContext
from ares.blue.tools.edit import edit_tools
from ares.blue.tools.edit_v2 import noop_guard_edit_tools
from ares.blue.tools.exec import exec_tools
from ares.blue.tools.guard import Guard, guard_exec_tools
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.protocol import Usage
from ares.tooling.runner import ToolResult


@dataclass
class Reply:
    rc: int = 0
    out: str = ""
    secs: float = 0.5
    timed_out: bool = False


@dataclass
class ScriptedSandbox:
    """Answers ``bash -lc CMD`` from ``replies`` (a default for anything unscripted),
    advances ``clock`` by the reply's seconds and records every command it really ran."""

    clock: FakeClock
    replies: dict[str, Reply] = field(default_factory=dict)
    default: Reply = field(default_factory=Reply)
    ran: list[str] = field(default_factory=list)
    logs: list[str] = field(default_factory=list)
    spec: Any = None  # make_ctx fills in a SandboxSpec

    def exec(self, argv: Sequence[str], *, timeout: float) -> ToolResult:
        cmd = argv[-1]
        self.ran.append(cmd)
        reply = self.replies.get(cmd, self.default)
        self.clock.advance(reply.secs)
        return ToolResult(list(argv), -1 if reply.timed_out else reply.rc, reply.out, "",
                          timed_out=reply.timed_out)

    def log_lines(self) -> Iterable[str]:
        return list(self.logs)

    def stop(self) -> None:
        pass


@dataclass
class Rig:
    """A context, a scripted sandbox and the guarded v2 tools."""

    ctx: ToolContext
    sandbox: ScriptedSandbox
    clock: FakeClock
    diag: V2Diagnostics
    guard: Guard
    tools: dict[str, BlueTool]

    def call(self, name: str, **args: Any) -> str:
        """One tool call as the loop makes it: charged first, then run; a ToolError comes
        back as ``error: ...`` text (what the model would see)."""
        self.ctx.meter.charge(Usage(tool_calls=1))
        tool = self.tools[name]
        try:
            return tool.invoke(tool.parse(args)).text
        except ToolError as exc:
            return f"error: {exc}"

    @property
    def ran(self) -> list[str]:
        return self.sandbox.ran


def make_rig(root: Path, files: dict[str, str] | None = None, *,
             replies: dict[str, Reply] | None = None, default: Reply | None = None,
             fast_fail_s: float = 1.0, family_threshold: int = 2, policy: str = "raw",
             protected: Sequence[Any] = (), guard_on: bool = True) -> Rig:
    clock = FakeClock()
    sandbox = ScriptedSandbox(clock, dict(replies or {}), default or Reply())
    ctx = make_ctx(root, files if files is not None else {"app.py": "x = 1\n"},
                   sandbox=sandbox, policy=policy, protected=protected)
    ctx.meter.clock = clock
    diag = V2Diagnostics()
    guard = Guard(ctx, diag, fast_fail_s=fast_fail_s, family_threshold=family_threshold)
    tools = {t.name: t for t in (*exec_tools(ctx), *edit_tools(ctx))}
    if guard_on:
        tools = guard_exec_tools(ctx, tools, guard)
        tools = noop_guard_edit_tools(ctx, tools, guard)
    return Rig(ctx, sandbox, clock, diag, guard, tools)


def failing(secs: float = 0.5, out: str = "build failed: error CS1002\nsecond line\n",
            rc: int = 1) -> Reply:
    return Reply(rc=rc, out=out, secs=secs)


Handler = Callable[[str], Reply]
