"""The ``RedEngine`` seam.

The Red agent is written against this interface so the foundation decision (custom
ReAct over LiteLLM vs. Strix vs. CAI — see ADR 0001) is reversible and does not
block the rest of the system. Whatever the implementation, it receives an
already-scope-checked target and never gets raw tool access: tools are reached
only through ``ares.tooling`` (which re-checks scope).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from ares.findings import Finding, VulnClass
from ares.red.auth import TargetAuth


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
    # Operator-supplied, authorized test credentials for the in-scope target (accounts /
    # cookie / bearer / headers). Optional; hidden from ``repr`` so a log line or traceback
    # never shows a secret. See :mod:`ares.red.auth`.
    auth: TargetAuth | None = field(default=None, repr=False)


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
