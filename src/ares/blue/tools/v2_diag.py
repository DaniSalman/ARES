"""The v2 diagnostics collector and note (design §9.1, task 1.3).

One :class:`V2Diagnostics` per v2 run. The guard, the no-op edit rejection, ``read_many``,
the graph and its queries, the repo map, the limit stop and (for the sweep arm) the phase
exits count into it; the arm writes ONE JSON note ``[ARES v2 diagnostics]`` into
``RemediationResult.harness_notes`` (the same mechanism as the sweep triage) and the same
facts as ``ares.v2.*`` span attributes.

``RemediationResult``, ``RunRecord`` and the funnel gain no field because of this: the note
is a harness note, and nothing in an oracle or a funnel stage reads it (a test compares the
models with a schema snapshot recorded before the v2 code existed).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

TITLE = "v2 diagnostics"
LIMIT_KINDS = ("time", "calls", "tokens", "cost")
GRAPH_QUERY_KINDS = ("find", "neighbors", "routes_touching", "unguarded_routes", "siblings",
                     "outline")
GRAPH_QUERY_KINDS_V21 = ("sinks",)  # added by the v2.1 tool; counted when used
GUARD_KINDS = ("repeat", "family", "run_tests_unsupported")


@dataclass
class V2Diagnostics:
    """Mutable counters of one v2 run."""

    sweep: bool = False  # ares-blue-v2-sweep: adds the phase and sweep fields to the note
    guard: dict[str, int] = field(default_factory=lambda: {
        "repeat": 0, "family": 0, "run_tests_unsupported": 0, "internal_errors": 0})
    noop_edits_rejected: int = 0
    read_many_calls: int = 0
    read_many_items: int = 0
    graph: dict[str, Any] = field(default_factory=lambda: {"status": "off"})
    graph_queries: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(GRAPH_QUERY_KINDS, 0))
    repo_map: bool = False
    limit_stop: str | None = None
    phase_exit_rejections: int = 0
    sweep_queries: int = 0
    auto_triaged: int = 0
    resolved_accepted: int = 0
    resolved_refused: int = 0
    # round-2 tuning (2026-11-30): what the context compaction, the finish step and the
    # graph-first gate did in the run (round 3: probe refusals removed, nudges added below)
    context: dict[str, int] = field(default_factory=lambda: {
        "compactions": 0, "observations_compacted": 0, "observations_elided": 0,
        "chars_saved": 0, "max_prompt_chars": 0})
    finish: dict[str, int] = field(default_factory=lambda: {
        "refusals": 0, "files_stripped": 0, "skip_markers_refused": 0})
    graph_gate: dict[str, int] = field(default_factory=lambda: {"refusals": 0})
    # round 3: the no-progress nudge (observations appended to a result, never a refusal)
    progress_nudge: dict[str, int] = field(default_factory=lambda: {"nudges": 0})
    # v2.1 arms only (None: a round-3 v2 run, and the note is then unchanged): what the sink
    # inventory step and the other-defect verdict did
    v21: dict[str, Any] | None = None
    # v2.2 arms only (None: every other run, and the note is then unchanged): the version and the
    # two switches of the gate and the nudge the run used
    v22: dict[str, Any] | None = None

    # -- counting ----------------------------------------------------------------

    def guard_hit(self, kind: str) -> None:
        if kind not in GUARD_KINDS:
            raise ValueError(f"unknown guard kind {kind!r}")
        self.guard[kind] += 1

    def guard_error(self) -> None:
        self.guard["internal_errors"] += 1

    def read_many(self, items: int) -> None:
        self.read_many_calls += 1
        self.read_many_items += items

    def graph_query(self, kind: str) -> None:
        if kind not in GRAPH_QUERY_KINDS and kind not in GRAPH_QUERY_KINDS_V21:
            raise ValueError(f"unknown graph query kind {kind!r}")
        self.graph_queries[kind] = self.graph_queries.get(kind, 0) + 1

    def set_graph(self, summary: dict[str, Any]) -> None:
        """The graph's own summary (status, digest, build_s, files, extractors, counts)."""
        self.graph = dict(summary)

    def set_limit_stop(self, kind: str | None) -> None:
        if kind is not None and kind not in LIMIT_KINDS:
            raise ValueError(f"unknown limit kind {kind!r}")
        self.limit_stop = kind

    # -- the note ----------------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        graph = {**self.graph, "queries": dict(self.graph_queries)}
        data: dict[str, Any] = {
            "guard": dict(self.guard),
            "noop_edits_rejected": self.noop_edits_rejected,
            "read_many": {"calls": self.read_many_calls, "items": self.read_many_items},
            "graph": graph,
            "repo_map": self.repo_map,
            "limit_stop": self.limit_stop,
            "tuning": {"context": dict(self.context), "finish": dict(self.finish),
                       "graph_gate": dict(self.graph_gate),
                       "progress_nudge": dict(self.progress_nudge)},
        }
        if self.v21 is not None:
            data["v21"] = dict(self.v21)
        if self.v22 is not None:
            data["v22"] = dict(self.v22)
        if self.sweep:
            data.update({
                "phase_exit_rejections": self.phase_exit_rejections,
                "sweep_queries": self.sweep_queries,
                "auto_triaged": self.auto_triaged,
                "resolved_elsewhere": {"accepted": self.resolved_accepted,
                                       "refused": self.resolved_refused},
            })
        return data

    def note(self) -> str:
        """The ``[ARES v2 diagnostics]`` block for ``harness_notes``."""
        body = json.dumps(self.as_dict(), indent=1, sort_keys=True, default=str)
        return f"[ARES {TITLE}]\n{body}"

    def span_attributes(self) -> dict[str, str | int | float | bool]:
        """The same facts as flat ``ares.v2.*`` span attributes."""
        out: dict[str, str | int | float | bool] = {}

        def put(prefix: str, value: Any) -> None:
            if isinstance(value, dict):
                for k, v in value.items():
                    put(f"{prefix}.{k}", v)
            elif value is None:
                out[prefix] = ""
            elif isinstance(value, bool | int | float | str):
                out[prefix] = value
            else:
                out[prefix] = json.dumps(value, sort_keys=True, default=str)

        for key, value in self.as_dict().items():
            put(f"ares.v2.{key}", value)
        return out
