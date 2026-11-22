"""The Red agent: proves vulnerabilities against an authorized target.

v1 is a single internal reasoning loop (recon -> interpret -> next tool -> assess
exploitability -> emit reproduction vector), implemented behind the
:class:`RedEngine` interface so the underlying foundation is swappable while the
team ratifies it (see docs/decisions/0001-red-agent-foundation.md). The engine
always runs inside the scope guard.
"""

from ares.red.engine import (
    AttackTrace,
    CustomReActEngine,
    Objective,
    RedEngine,
    Step,
    Target,
)

__all__ = ["AttackTrace", "CustomReActEngine", "Objective", "RedEngine", "Step", "Target"]
