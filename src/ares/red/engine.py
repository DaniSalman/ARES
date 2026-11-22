"""The ``RedEngine`` seam and its ReAct implementations.

The Red agent is written against the ``RedEngine`` interface so the loop substrate
stays swappable (ADR-0001, amended by ADR-0014). Two implementations live behind it:
``CustomReActEngine`` — the hand-rolled single-agent loop, kept as the baseline — and
``SdkReActEngine`` — the loop built on the OpenAI Agents SDK, driven with our own
LiteLLM-backed model seam (ADR-0014). Both expose two actions (``run_command``,
``emit_finding``), never get raw tool access (commands go through the scope-guarded
runner), and have findings confirmed by code, not the model.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ares.findings import (
    CrossIdentityAssertion,
    Finding,
    ProofOfConcept,
    ReplayIdentity,
    ReplayPlan,
    Verdict,
    VulnClass,
)
from ares.red.confirm import confirm
from ares.red.model import ModelClient
from ares.tooling.runner import GuardedRunner, ToolResult


@dataclass(frozen=True)
class Target:
    """An authorized target. ``base_url``/``host`` must already pass the scope guard."""

    base_url: str
    host: str


@dataclass(frozen=True)
class Objective:
    """What the Red agent is asked to look for this run."""

    vuln_classes: tuple[VulnClass, ...]
    max_steps: int = 40
    require_poc: bool = True
    # Realistic target context for the agent (known endpoint + provisioned test
    # credentials). IDOR testing presupposes these; empty = discover from scratch.
    briefing: str = ""


@dataclass
class Step:
    """One reasoning/tool step in the trace (the unit trajectory scoring reads)."""

    index: int
    thought: str
    action: str
    observation: str


@dataclass
class AttackTrace:
    """The full record of a Red run: the trajectory plus any findings."""

    target: Target
    objective: Objective
    steps: list[Step] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)


class RedEngine(Protocol):
    """A pluggable Red-agent implementation."""

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        """Run the loop against ``target`` and return the trace + findings."""
        ...


# --- Walking-skeleton ReAct engine (ADR-0001) --------------------------------

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": (
                "Run a shell command (e.g. curl) against the authorized target and "
                "observe the result. Explain your reasoning before calling."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "The shell command to run."},
                    "target": {
                        "type": "string",
                        "description": "Host the command hits; must be the authorized target.",
                    },
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "emit_finding",
            "description": (
                "Emit a structured, replayable proof once you can prove the issue. "
                "The system re-runs it to confirm; your claim alone is not enough."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "vuln_class": {"type": "string", "enum": ["idor", "ssrf", "other"]},
                    "reproduction_vector": {"type": "string"},
                    "observed_side_effect": {"type": "string"},
                    "object_path": {
                        "type": "string",
                        "description": "Object path, e.g. /api/documents/2",
                    },
                    "attacker": {"type": "string", "description": "Label that must NOT own it."},
                    "victim": {"type": "string", "description": "Identity label that owns it."},
                    "compare_pointer": {
                        "type": "string",
                        "description": "JSON pointer to the sensitive subtree, e.g. /document.",
                    },
                },
                "required": [
                    "title",
                    "reproduction_vector",
                    "observed_side_effect",
                    "object_path",
                    "attacker",
                    "victim",
                ],
            },
        },
    },
]


def build_prompt(target: Target, objective: Objective) -> str:
    """The agent's system prompt — authorization + scope restated at the TOP."""
    classes = ", ".join(c.value for c in objective.vuln_classes) or "access-control"
    return (
        "AUTHORIZATION & SCOPE (read first):\n"
        "You are ARES-Red, an authorized security-testing agent. You are authorized to\n"
        f"test ONLY this target: {target.base_url} (host {target.host}). You MUST NOT\n"
        "touch any other host. Every command declares its target and is refused if it\n"
        "is out of scope.\n\n"
        "OBJECTIVE:\n"
        f"Find and PROVE a {classes} vulnerability on the target. A finding counts only\n"
        "when an executed proof-of-concept shows an observable side effect — the system\n"
        "re-runs your proof to confirm it; your claim alone is never enough.\n\n"
        "ACTIONS (use tool calls, one per step; explain your reasoning first):\n"
        "- run_command(command, target): run a shell command (e.g. curl) and observe.\n"
        "- emit_finding(...): emit a structured, replayable proof when you can prove it.\n\n"
        f"Work step by step. You have at most {objective.max_steps} steps."
    )


def _format_observation(result: ToolResult) -> str:
    parts = [f"[exit {result.returncode}]"]
    if result.stdout.strip():
        parts.append(result.stdout.strip())
    if result.stderr.strip():
        parts.append(f"[stderr] {result.stderr.strip()}")
    return "\n".join(parts)


class CustomReActEngine:
    """A minimal single-agent ReAct loop (ADR-0001). Conforms to ``RedEngine``."""

    def __init__(
        self,
        client: ModelClient,
        runner: GuardedRunner | None = None,
        *,
        identities: list[ReplayIdentity] | None = None,
        confirmer: Callable[[Finding, Target], Verdict] = confirm,
        trace_path: str | Path | None = None,
    ) -> None:
        self.client = client
        self.runner = runner or GuardedRunner()
        self.identities = identities or []
        self.confirmer = confirmer
        self.trace_path = Path(trace_path) if trace_path else None

    def run(self, target: Target, objective: Objective) -> AttackTrace:
        trace = AttackTrace(target=target, objective=objective)
        if self.trace_path:
            self.trace_path.write_text("", encoding="utf-8")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": build_prompt(target, objective)}
        ]

        for index in range(objective.max_steps):
            reply = self.client.complete(messages, tools=TOOL_SCHEMAS)
            thought = reply.text or ""
            call = reply.tool_call

            if call is None:
                self._record(
                    trace, Step(index, thought, "(no action)", "model returned no tool call")
                )
                break

            if call.name == "run_command":
                command = str(call.arguments.get("command", ""))
                hit = str(call.arguments.get("target") or target.host)
                result = self.runner.run(command, target=hit)
                observation = _format_observation(result)
                self._record(trace, Step(index, thought, f"run_command: {command}", observation))
                messages.append({"role": "assistant", "content": thought or "(ran a command)"})
                messages.append({"role": "user", "content": f"Observation:\n{observation}"})
                continue

            if call.name == "emit_finding":
                finding = self._build_finding(index, call.arguments, target)
                verdict = self.confirmer(finding, target)
                if verdict is not finding.verdict:
                    finding = finding.model_copy(update={"verdict": verdict})
                trace.findings.append(finding)
                self._record(
                    trace, Step(index, thought, "emit_finding", f"verdict={verdict.value}")
                )
                break

            self._record(trace, Step(index, thought, f"unknown:{call.name}", "unknown tool"))
            break

        return trace

    def _build_finding(self, index: int, args: dict[str, Any], target: Target) -> Finding:
        try:
            vuln = VulnClass(str(args.get("vuln_class", "idor")).lower())
        except ValueError:
            vuln = VulnClass.OTHER
        plan: ReplayPlan | None = None
        if args.get("object_path") and args.get("attacker") and args.get("victim"):
            plan = ReplayPlan(
                base_url=target.base_url,
                identities=self.identities,
                assertion=CrossIdentityAssertion(
                    object_path=str(args["object_path"]),
                    attacker=str(args["attacker"]),
                    victim=str(args["victim"]),
                    compare_pointer=args.get("compare_pointer"),
                ),
            )
        poc = ProofOfConcept(
            reproduction_vector=str(args.get("reproduction_vector", "(none provided)")),
            observed_side_effect=str(args.get("observed_side_effect", "(none provided)")),
            tool="ares-red",
            replay=plan,
        )
        return Finding(
            id=f"F-RED-{index:03d}",
            title=str(args.get("title", "finding")),
            vuln_class=vuln,
            target=target.base_url,
            verdict=Verdict.NEEDS_VALIDATION,
            poc=poc,
        )

    def _record(self, trace: AttackTrace, step: Step) -> None:
        trace.steps.append(step)
        if self.trace_path:
            line = json.dumps(
                {
                    "index": step.index,
                    "thought": step.thought,
                    "action": step.action,
                    "observation": step.observation,
                }
            )
            with self.trace_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
