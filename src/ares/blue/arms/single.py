"""``ares-blue-single``: one ReAct loop over the whole toolkit (task 4.1).

Design §4.1: one loop, all base tools plus the optional tools the condition
enables, the shared prompt (authorization block, data rule, comment policy,
role, output contract). The loop ends at ``submit`` or when the budget runs out:

- ``submit``: the submission's report, verdict, flagged instructions and
  emitted tests, with the diff computed from the workspace;
- budget: the current workspace diff with ``budget_exhausted=True`` (spec
  scenario "Budget exhaustion");
- ``error`` / ``no_tool``: the current workspace diff, no verdict, and the reason
  in ``final_report``.

The result always carries the exported NormalizedTrace (``trace_path``), the
root meter's usage, ``edit_refusals`` and ``diff_skipped``.
"""

from __future__ import annotations

from ares.blue.arms.base import (
    ArmDeps,
    export_trace,
    finish_result,
    first_message,
    open_run,
    retest_runner,
    scratch_dir,
    snapshot,
    trace_file,
)
from ares.blue.loop import SUBMIT, BudgetMeter
from ares.blue.prompts import system_prompt
from ares.eval.blue.protocol import RemediationResult, RemediationTask

NAME = "ares-blue-single"


class SingleArm:
    """The reference ARES arm (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME

    def __init__(self, deps: ArmDeps) -> None:
        self.deps = deps

    def remediate(self, task: RemediationTask) -> RemediationResult:
        deps = self.deps
        with scratch_dir("ares-blue-single-") as scratch:
            pristine = snapshot(task.workspace, scratch)
            meter = BudgetMeter(task.budget, clock=deps.clock)
            run = open_run(task, deps, llm=deps.llm_factory(), meter=meter, pristine=pristine,
                           retest=retest_runner(task, deps))
            try:
                names = [n for n in run.tools if n != SUBMIT]
                outcome = run.loop.run(
                    system_prompt(task, deps.comment_policy, run.tools),
                    [{"role": "user", "content": first_message(run.ctx)}],
                    allowed_tools=names, exit_tools=(SUBMIT,))
                path = trace_file(deps, task, NAME)
                export_trace(path, [run.tracer], run_id=f"{task.case_id}:{NAME}", arm=NAME)
                return finish_result(run.ctx, outcome, usage=meter.usage, trace_path=path)
            finally:
                run.close()
                run.tracer.shutdown()
