"""The Blue agent: reads an attack trace and patches the weakness.

v1 is a single reasoning loop: ingest the Red trace -> localize the vulnerable
code/config -> draft a diff-level patch (opened as a PR) -> hand back for
re-verification. Implemented in Iteration 2 (see docs/ITERATION_PLAN.md).
"""

from ares.blue.agent import BlueAgent, PatchProposal

__all__ = ["BlueAgent", "PatchProposal"]
