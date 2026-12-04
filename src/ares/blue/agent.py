"""The Blue agent entry point: ``BlueAgent.propose_patch`` (task 5.1).

Spec "BlueAgent entry point preserved": ``propose_patch(finding, trace)`` keeps
its signature. It applies the exposure filter BEFORE any model sees the finding
or the trace, runs the arm the :class:`~ares.blue.config.BlueConfig` names, and
returns a :class:`PatchProposal` built from the arm's result.

Exposure filter (scenario "Blind exposure hides the trace payload"):

- ``blind``: the report is :func:`ares.eval.blue.render.render_blind` (class,
  endpoint, target, observed impact; no payload, reproduction vector or
  evidence), and the Red ``AttackTrace`` is NEVER put into any message: its step
  observations and requests carry the payload, and redaction cannot be proven
  complete for free text.
- ``full``: :func:`ares.eval.blue.render.render_full` plus the trace's steps
  (thought, action, observation), each capped.

Everything else (workspace, sandbox, budget, model, temperature) is given to the
constructor, so the evaluator and the re-test loop build the agent the same way.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ares.blue.arms import ArmDeps, build_arm
from ares.blue.arms.base import RetestFactory, SandboxFactory
from ares.blue.arms.v2_build import build_v2_arm
from ares.blue.config import BlueConfig, V2Config
from ares.blue.loop import LLMBackend
from ares.eval.blue.protocol import (
    BASE_TOOLS,
    SHARED_TEMPERATURE,
    Budget,
    ProtectedPath,
    RemediationTask,
)
from ares.eval.blue.render import render_blind, render_full
from ares.findings import Finding
from ares.red.engine import AttackTrace

AgentExposure = Literal["blind", "full"]
MAX_STEP_CHARS = 2000
MAX_TRACE_STEPS = 40


@dataclass
class PatchProposal:
    """A drafted fix for a confirmed finding."""

    finding_id: str
    component: str
    diff: str                 # unified diff to apply to the target's working copy
    rationale: str            # why this closes the vuln without regression


def _cap(text: str) -> str:
    return text if len(text) <= MAX_STEP_CHARS else text[:MAX_STEP_CHARS] + " [truncated]"


def filtered_report(finding: Finding, trace: AttackTrace, exposure: AgentExposure) -> str:
    """What the arm's model may see of the finding and the trace (exposure filter)."""
    if exposure == "blind":
        return render_blind(finding)  # the trace is never shown under blind
    if exposure != "full":
        raise ValueError(f"exposure must be 'blind' or 'full', got {exposure!r}")
    lines = [render_full(finding).rstrip("\n")]
    steps = trace.steps[:MAX_TRACE_STEPS]
    if steps:
        lines.append("Red attack trace:")
        for s in steps:
            lines += [f"  Step {s.index}:", f"    Thought: {_cap(s.thought)}",
                      f"    Action: {_cap(s.action)}", f"    Observation: {_cap(s.observation)}"]
        if len(trace.steps) > len(steps):
            lines.append(f"  ({len(trace.steps) - len(steps)} more step(s) not shown)")
    return "\n".join(lines) + "\n"


def default_llm_factory(model_name: str, temperature: float) -> Callable[[], LLMBackend]:
    def make() -> LLMBackend:
        from ares.blue.llm_litellm import ChatLiteLLMBackend

        return ChatLiteLLMBackend(model_name, temperature)

    return make


class BlueAgent:
    """Turns a confirmed finding + its trace into a patch proposal."""

    def __init__(
        self,
        config: BlueConfig | V2Config | None = None,
        *,
        exposure: AgentExposure = "blind",
        workspace_for: Callable[[str], Path] | None = None,
        sandbox_for: SandboxFactory | None = None,
        llm_factory: Callable[[], LLMBackend] | None = None,
        budget: Budget | None = None,
        model_name: str = "",
        temperature: float = SHARED_TEMPERATURE,
        tools: frozenset[str] = BASE_TOOLS,
        protected_paths: tuple[ProtectedPath, ...] = (),
        retest_for: RetestFactory | None = None,
        trace_dir: Path | None = None,
    ) -> None:
        self.config = config
        self.exposure = exposure
        self.workspace_for = workspace_for
        self.sandbox_for = sandbox_for
        self.llm_factory = llm_factory
        self.budget = budget
        self.model_name = model_name
        self.temperature = temperature
        self.tools = tools
        self.protected_paths = protected_paths
        self.retest_for = retest_for
        self.trace_dir = trace_dir

    def propose_patch(self, finding: Finding, trace: AttackTrace) -> PatchProposal:
        if self.config is None or self.workspace_for is None or self.budget is None:
            raise RuntimeError("BlueAgent needs a BlueConfig, a workspace provider and a "
                               "budget to propose a patch")
        report = filtered_report(finding, trace, self.exposure)  # before any model call
        component = finding.component or ""
        workspace = self.workspace_for(component)
        task = RemediationTask(case_id=finding.id, workspace=workspace, report=report,
                               exposure=self.exposure, protected_paths=self.protected_paths,
                               tools=self.tools, budget=self.budget)
        llm = self.llm_factory or default_llm_factory(self.model_name, self.temperature)
        deps = ArmDeps(llm_factory=llm, sandbox_for=self.sandbox_for,
                       retest_for=self.retest_for, trace_dir=self.trace_dir)
        arm = (build_v2_arm(self.config, deps) if isinstance(self.config, V2Config)
               else build_arm(self.config, deps))
        result = arm.remediate(task)
        return PatchProposal(finding_id=finding.id, component=component, diff=result.diff,
                             rationale=result.final_report)
