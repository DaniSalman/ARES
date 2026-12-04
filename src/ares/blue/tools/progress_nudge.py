"""The no-progress nudge: one short note after a long stretch with no edit (round-3 tuning, T3.4).

Round 2: 14 of 24 private runs read for 74 to 147 calls and never edited (the cause was the context
compaction, T3.2, not the model's plan). Whatever the cause of a stall, a run that only looks should
be asked once to commit to a hypothesis. This wrapper counts the calls the model makes since its
last PROGRESS (a call that changed a file, or a phase exit: ``finish_*``, ``back_to_patch``,
``submit``) and, once the count reaches ``after``, appends ONE short observation to the result of
that call. It is NOT a refusal: the call runs and returns what it always returns, the observation
is extra text under it, and the counter restarts, so a stall of ``2 * after`` calls is told twice,
at most :data:`MAX_NUDGES` times in a run. It shows the model no count, no budget and no limit, and
it says nothing about attacking: it asks for a hypothesis and the next step of the current task.

Progress is a successful ``edit``/``write`` (the tool reports an edited file) or, when the guard is
on, any call after which the guard's tree fingerprint changed (a ``sed -i`` through ``shell`` is an
edit too). The wrapper reads nothing else: no result text, no oracle, no case information.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from pydantic import BaseModel

from ares.blue.loop import BlueTool, ToolOutput
from ares.blue.tools.guard import Guard
from ares.blue.tools.v2_diag import V2Diagnostics

MAX_NUDGES = 3
PROGRESS_TOOLS = ("finish_", "back_to_patch", "submit")  # name prefixes and names: phase exits
NOTE = (
    "[ARES note] You have only read and searched for a while. Say what you now think the "
    "vulnerable code is and what its fix is, then take the next step of your current task "
    "(make the edit, or call your phase's exit tool). Read further only to answer one "
    "specific open question.")


# Blue v2.2: the same observation, asking for the root cause and the fixes considered and rejected
# instead of "make the edit" (a v2 run was pushed into a premature commit at the first nudge).
NOTE_ROOT_CAUSE = (
    "[ARES note] You have only read and searched for a while. Before your next step, say in a "
    "few sentences what you now believe the root cause is (the code that makes the wrong "
    "decision, and the rule it should apply instead) and why the other fixes you considered "
    "would not close it. If one specific question is still open, read to answer it; otherwise "
    "continue with the step of your current task that follows from that root cause.")


@dataclass
class NudgeState:
    since_progress: int = 0
    nudges: int = 0


def _is_exit(name: str) -> bool:
    return name.startswith(PROGRESS_TOOLS)


def progress_nudge_tools(tools: dict[str, BlueTool], diag: V2Diagnostics, *, after: int,
                         guard: Guard | None = None, state: NudgeState | None = None,
                         max_nudges: int = MAX_NUDGES, note: str = NOTE
                         ) -> dict[str, BlueTool]:
    """``tools`` with every tool wrapped to count calls since the last progress and to append
    the observation ``note`` once ``after`` of them have passed (``after`` 0: ``tools``
    unchanged). ``note`` is :data:`NOTE` for the round-3 arms, :data:`NOTE_ROOT_CAUSE` for v2.2."""
    if after <= 0:
        return tools
    state = state if state is not None else NudgeState()

    def wrap(tool: BlueTool) -> BlueTool:
        inner = tool.fn
        exit_tool = _is_exit(tool.name)

        def run(args: BaseModel) -> ToolOutput | str:
            state.since_progress += 1  # a refused or failing call is a call too
            epoch = guard.epoch if guard is not None else 0
            res = inner(args)
            out = ToolOutput(text=res) if isinstance(res, str) else res
            moved = guard is not None and guard.epoch != epoch
            if exit_tool or out.files_edited or moved:
                state.since_progress = 0
                return res
            if state.since_progress >= after and state.nudges < max_nudges:
                state.nudges += 1
                state.since_progress = 0
                diag.progress_nudge["nudges"] += 1
                return replace(out, text=f"{out.text}\n\n{note}")
            return res

        return replace(tool, fn=run)

    return {name: wrap(tool) for name, tool in tools.items()}
