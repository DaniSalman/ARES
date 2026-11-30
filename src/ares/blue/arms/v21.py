"""``ares-blue-v21``: Blue v2.1, the non-phased arm (2026-11-30).

The round-3 ``ares-blue-v2`` arm with the general fixes of the round-3 diagnosis, as a new arm so
that the round-3 arm stays as it was: the v2.1 role prompt (:data:`ares.blue.prompts.ROLE_V21`: a
report-independent inventory of the dangerous operations, every verified real vulnerability fixed
whatever its class, a report's "that is fine" verified by reading, least-privilege and minimal
fixes verified with the repository's own tests and build), the v2.1 ``graph_query`` (a ``sinks``
kind, a ``siblings`` that degrades to a result, the authn-only note) and route extraction for
hand-rolled dispatch. Everything else (the guard, ``read_many``, the graph-first gate, the finish
step, the no-progress nudge, the held-diff delivery) is the v2 arm's, unchanged.
"""

from __future__ import annotations

from ares.blue.arms.v2 import V2Arm
from ares.blue.config import V21Config
from ares.blue.prompts import ROLE_V21
from ares.blue.tools.v2_diag import V2Diagnostics

NAME = "ares-blue-v21"


class V21Arm(V2Arm):
    """``ares-blue-v21`` (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME
    config_cls = V21Config
    role = ROLE_V21
    scratch_prefix = "ares-blue-v21-"

    def new_diag(self) -> V2Diagnostics:
        diag = V2Diagnostics()
        diag.v21 = {"version": "2.1"}
        return diag
