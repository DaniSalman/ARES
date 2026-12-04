"""``ares-blue-v2``: one ReAct conversation over the frozen toolkit, guarded, with
``read_many`` and ``graph_query`` (design §3; task 5.1).

Assembled from the v2 pieces: the v2 role prompt (:func:`ares.blue.prompts.system_prompt_v2`),
the fail-fast guard and no-op edit rejection (:mod:`ares.blue.tools.guard`,
:mod:`ares.blue.tools.edit_v2`), ``read_many``, the semantic graph and ``graph_query`` (built
from the workspace at run start), the optional repo map, the held-diff delivery at a limit stop
and the v2 diagnostics note. The loop is the shared, unchanged ``BlueLoop``; the arm shows the
model no budget information and ends, like ``ares-blue-single``, at ``submit`` or on a limit,
with the workspace diff as it stands.
"""

from __future__ import annotations

from ares.blue.arms.base import (
    ArmDeps,
    export_trace,
    retest_runner,
    scratch_dir,
    snapshot,
    trace_file,
)
from ares.blue.arms.v2_common import open_v2_run, v2_finish
from ares.blue.config import V2Config
from ares.blue.loop import SUBMIT, BudgetMeter
from ares.blue.prompts import ROLE_V2, system_prompt_v2
from ares.blue.tools.v2_diag import V2Diagnostics
from ares.eval.blue.protocol import RemediationResult, RemediationTask

NAME = "ares-blue-v2"


class V2Arm:
    """``ares-blue-v2`` (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME
    # what a subclass (the v2.1 arm) changes: its config class, its role prompt, its scratch name
    config_cls: type[V2Config] = V2Config
    role = ROLE_V2
    scratch_prefix = "ares-blue-v2-"

    def __init__(self, deps: ArmDeps, config: V2Config | None = None) -> None:
        self.deps = deps
        self.config = config or self.config_cls.model_validate({"arm": self.name})
        if self.config.arm != self.name:
            raise ValueError(f"{self.name}: given the configuration of {self.config.arm!r}")

    def new_diag(self) -> V2Diagnostics:
        return V2Diagnostics()

    def remediate(self, task: RemediationTask) -> RemediationResult:
        deps = self.deps
        diag = self.new_diag()
        with scratch_dir(self.scratch_prefix) as scratch:
            pristine = snapshot(task.workspace, scratch)
            meter = BudgetMeter(task.budget, clock=deps.clock)
            run = open_v2_run(task, deps, self.config, llm=deps.llm_factory(), meter=meter,
                              pristine=pristine, diag=diag, retest=retest_runner(task, deps))
            parts = run.parts
            try:
                names = [n for n in parts.tools if n != SUBMIT]
                outcome = parts.loop.run(
                    system_prompt_v2(task, deps.comment_policy, parts.tools, role=self.role),
                    [{"role": "user", "content": run.first_message(task)}],
                    allowed_tools=names, exit_tools=(SUBMIT,))
                run.finish_graph_note()
                path = trace_file(deps, task, self.name)
                export_trace(path, [parts.tracer], run_id=f"{task.case_id}:{self.name}",
                             arm=self.name)
                return v2_finish(parts.ctx, outcome, usage=meter.usage, trace_path=path,
                                 budget=task.budget, diag=diag)
            finally:
                parts.close()
                parts.tracer.shutdown()
