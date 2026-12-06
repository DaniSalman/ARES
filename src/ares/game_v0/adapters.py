"""The only two doors between the game and the agents.

The orchestrator never imports a concrete agent. A Red that cannot do a bypass
returns ``[]`` from :meth:`RedAdapter.bypass`; the game is still valid.
"""

from __future__ import annotations

import subprocess  # noqa: S404 - fixed git invocations, never a shell
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from ares.game_v0.models import Candidate, GameFinding


class RemediationRequest(BaseModel):
    """What Blue receives. Mirrors Blue's ``RemediationTask`` (see design.md)."""

    finding_id: str
    title: str = ""
    vuln_class: str
    component: str | None
    description: str
    workspace: Path  # a copy of the source; a throwaway git repository
    protected_paths: list[str]
    attempt: int  # 1 for the first try
    diagnostic: str | None = None  # why the previous attempt was not kept
    exploit: str | None = None  # only when blue_exposure == "known_exploit"


class RemediationReply(BaseModel):
    diff: str  # git-style diff relative to the workspace root
    claimed_verdict: str | None = None  # logged, never trusted
    cost_usd: float = 0.0


class RedReply(BaseModel):
    candidates: list[Candidate]
    cost_usd: float = 0.0


class RedAdapter(Protocol):
    def explore(self, target_url: str) -> RedReply:
        """Full exploration of the target as it is now."""
        ...

    def bypass(self, target_url: str, fixed: list[GameFinding]) -> RedReply:
        """Try variants of findings that were just fixed. May return nothing."""
        ...


class BlueAdapter(Protocol):
    def remediate(self, request: RemediationRequest) -> RemediationReply:
        """Edit the workspace copy and return the diff."""
        ...


def workspace_diff(workspace: Path) -> str:
    """The diff of everything changed in a workspace made by ``GitLayer.workspace``."""
    subprocess.run(["git", "add", "-A"], cwd=workspace, check=True, capture_output=True)  # noqa: S603, S607
    out = subprocess.run(  # noqa: S603
        ["git", "diff", "--cached", "--binary", "HEAD"],  # noqa: S607
        cwd=workspace, check=True, capture_output=True, text=True,
    )
    return out.stdout
