"""Blue agent skeleton (Iteration 2)."""

from __future__ import annotations

from dataclasses import dataclass

from ares.findings import Finding
from ares.red.engine import AttackTrace


@dataclass
class PatchProposal:
    """A drafted fix for a confirmed finding."""

    finding_id: str
    component: str
    diff: str                 # unified diff to apply to the target's working copy
    rationale: str            # why this closes the vuln without regression


class BlueAgent:
    """Turns a confirmed finding + its trace into a patch proposal."""

    def propose_patch(self, finding: Finding, trace: AttackTrace) -> PatchProposal:
        raise NotImplementedError(
            "BlueAgent.propose_patch is implemented in Iteration 2 "
            "(see backlog: 'Blue agent patch generation')."
        )
