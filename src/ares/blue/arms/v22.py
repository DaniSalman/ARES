"""``ares-blue-v22``: Blue v2.2, the non-phased arm (2026-12-04).

The round-3 ``ares-blue-v2`` arm with four general fixes for root causes a paid-run diagnosis found,
as a new arm so that the round-3 arm (and v2.1) stay as they were. It is v2 plus these four and
nothing else (no sinks inventory, no dispatch routes: the graph and ``graph_query`` are v2's):

1. the role (:data:`ares.blue.prompts.ROLE_V22`): "do not change behaviour a legitimate caller
   relies on" is gone (it made the agent keep a vulnerable, documented feature), the access rule is
   applied as written with the narrowest reading, and "make the smallest correct change; touch only
   the files the fix needs" is back;
2. "fix every place that has the same flaw" is narrowed to the sites that make the SAME grant or
   decision as the reported flaw, and an edit outside the localized file is justified in the final
   report;
3. the graph-first gate lets ONE search over the report's own words through before the first
   ``graph_query`` (config ``graph_first_lexical``);
4. the no-progress nudge asks for the root cause and why the other fixes considered would not close
   it, instead of "make the edit", and its first nudge comes later (config ``nudge_style``,
   ``no_progress_nudge``).

Everything else (the guard, ``read_many``, the finish step, the held-diff delivery) is the v2 arm's.
"""

from __future__ import annotations

from ares.blue.arms.v2 import V2Arm
from ares.blue.config import V2Config, V22Config
from ares.blue.prompts import ROLE_V22
from ares.blue.tools.v2_diag import V2Diagnostics

NAME = "ares-blue-v22"


def v22_marker(config: V2Config) -> dict[str, object]:
    """The v2.2 block of the diagnostics note: the version and the switches the run used."""
    if not isinstance(config, V22Config):
        raise TypeError(f"{config.arm}: not a v2.2 configuration")
    return {"version": "2.2", "graph_first_lexical": config.graph_first_lexical,
            "nudge_style": config.nudge_style, "no_progress_nudge": config.no_progress_nudge}


class V22Arm(V2Arm):
    """``ares-blue-v22`` (a :class:`~ares.eval.blue.protocol.BlueSystem`)."""

    name = NAME
    config_cls = V22Config
    role = ROLE_V22
    scratch_prefix = "ares-blue-v22-"

    def new_diag(self) -> V2Diagnostics:
        diag = V2Diagnostics()
        diag.v22 = v22_marker(self.config)
        return diag
