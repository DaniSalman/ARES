"""The planner's view of the graph: a reference-faithful overview plus id-based lookups.

Blocks and caps follow ARTEX at ``BaaRai/ARTEX@e38f58d`` (``agent/tools.go`` overview,
``agent/tools_digest.go`` summaries; [BaaRai@pin]): open intents 30 by priority, running,
recently settled 12, findings 10, the newest 20 *unhidden* facts, active summaries 15 by
freshest member. Intent lineage is shown as parent/yield ids; older supporting facts are NOT
inlined (D-S3-1) — the planner fetches them by id. A node is hidden only while an active
summary covers it AND it is cold (per-member revival, MR6). All output is redacted.
"""

from __future__ import annotations

from typing import Any

from ares.red.graph.redaction import redact_graph_text
from ares.red.graph.types import EdgeRelation, NodeKind
from ares.red.planner.hotcold import hot_set
from ares.red.planner.store_v2 import TERMINAL_STATES, V2Graph

__all__ = ["CAPS", "expand_summary", "hidden_ids", "node_detail", "render", "worker_trace"]

CAPS = {
    "open": 30,
    "settled": 12,
    "findings": 10,
    "facts": 20,
    "summaries": 15,
}


def _clip(text: Any, cap: int = 200) -> str:
    flat = " ".join(redact_graph_text(str(text or "")).split())
    return flat if len(flat) <= cap else flat[: cap - 1] + "…"


def _ids(ids: list[int]) -> str:
    return ",".join(f"#{i}" for i in ids) or "-"


def hidden_ids(graph: V2Graph) -> set[int]:
    """Covered by an active summary AND not hot right now."""
    nodes, edges = graph.snapshot()
    hot = hot_set(nodes, edges)
    return {i for i in graph.covered_ids() if i not in hot}


def _intent_line(graph: V2Graph, row: dict[str, Any], *, with_state: bool = False) -> str:
    nid = int(row["id"])
    parents = graph.parents(nid, EdgeRelation.DERIVED_FROM.value)
    yields = graph.children(nid, EdgeRelation.YIELDS.value)
    produced = graph.children(nid, EdgeRelation.PRODUCES.value)
    state = f" {row['state']}" if with_state else ""
    return (
        f"- #{nid}{state} p={graph.priority(row)}: {_clip(row['label'])} "
        f"| parents {_ids(parents)} | produced {_ids(produced)} | yields {_ids(yields)}"
    )


def render(graph: V2Graph) -> str:
    rows = graph.rows()
    hidden = hidden_ids(graph)
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for r in rows.values():
        by_kind.setdefault(r["kind"], []).append(r)

    out: list[str] = [f"[GRAPH OVERVIEW — round {graph.round_no()}]"]

    out.append("GOALS:")
    for r in by_kind.get(NodeKind.GOAL.value, []):
        out.append(f"- #{r['id']} {r['state']}: {_clip(r['label'])}")

    intents = by_kind.get(NodeKind.INTENT.value, [])
    opens = sorted(
        (r for r in intents if r["state"] == "open"),
        key=lambda r: (-graph.priority(r), r["id"]),
    )
    out.append(f"OPEN INTENTS ({min(len(opens), CAPS['open'])} of {len(opens)}):")
    out += [_intent_line(graph, r) for r in opens[: CAPS["open"]]]

    running = [r for r in intents if r["state"] == "running"]
    out.append(f"RUNNING INTENTS ({len(running)}):")
    out += [_intent_line(graph, r) for r in running]

    settled = sorted(
        (r for r in intents if r["state"] in TERMINAL_STATES and r["id"] not in hidden),
        key=lambda r: -r["id"],
    )
    out.append(f"RECENTLY SETTLED INTENTS (newest {CAPS['settled']}):")
    out += [_intent_line(graph, r, with_state=True) for r in settled[: CAPS["settled"]]]

    findings = sorted(by_kind.get(NodeKind.FINDING.value, []), key=lambda r: -r["id"])
    out.append(f"FINDINGS (system verdicts; newest {CAPS['findings']}):")
    for r in findings[: CAPS["findings"]]:
        out.append(f"- #{r['id']} verdict={r['verdict']}: {_clip(r['label'])}")

    facts = sorted(
        (r for r in by_kind.get(NodeKind.FACT.value, []) if r["id"] not in hidden),
        key=lambda r: -r["id"],
    )
    out.append(f"RECENT FACTS (newest {CAPS['facts']} not folded):")
    for r in facts[: CAPS["facts"]]:
        producer = graph.parents(int(r["id"]), EdgeRelation.PRODUCES.value)
        text = r["label"] or r["evidence"]
        out.append(
            f"- #{r['id']} {r['confidence'] or r['state']}"
            f"{' origin' if r['state'] == 'origin' else ''}"
            f"{' dismissed' if r['state'] == 'dismissed' else ''}: {_clip(text)} "
            f"| produced by {_ids(producer)}"
        )

    summaries = []
    for s in graph.active_summaries():
        members = graph.members(int(s["id"]))
        summaries.append((max(members, default=0), s, members))
    summaries.sort(key=lambda t: -t[0])
    out.append(f"SUMMARIES OF FOLDED BRANCHES (freshest {CAPS['summaries']}):")
    for _, s, members in summaries[: CAPS["summaries"]]:
        shown = [m for m in members if m in hidden]
        out.append(
            f"- #{s['id']} covers {_ids(members)} (folded now: {len(shown)}): "
            f"{_clip(s['label'], 300)}"
        )

    out.append(
        "Use get_node / expand_summary / get_worker_trace with ids above for full evidence."
    )
    return "\n".join(out)


def node_detail(graph: V2Graph, node_id: int) -> str:
    row = graph.node(node_id)
    if row is None:
        return f"#{node_id}: no such node in this run"
    lines = [
        f"#{node_id} kind={row['kind']} state={row['state']}"
        + (f" confidence={row['confidence']}" if row["confidence"] else "")
        + (f" verdict={row['verdict']}" if row["verdict"] else ""),
        f"label: {_clip(row['label'], 600)}",
    ]
    if row["evidence"]:
        lines.append(f"evidence: {_clip(row['evidence'], 600)}")
    for rel in EdgeRelation:
        ps = graph.parents(node_id, rel.value)
        cs = graph.children(node_id, rel.value)
        if ps:
            lines.append(f"{rel.value} from: {_ids(ps)}")
        if cs:
            lines.append(f"{rel.value} to: {_ids(cs)}")
    return "\n".join(lines)


def expand_summary(graph: V2Graph, summary_id: int) -> str:
    row = graph.node(summary_id)
    if row is None or row["kind"] != NodeKind.SUMMARY.value:
        return f"#{summary_id}: not a summary of this run"
    members = graph.members(summary_id) or graph.payload(row).get("members", [])
    lines = [f"summary #{summary_id} ({row['state']}): {_clip(row['label'], 600)}"]
    for m in members:
        mrow = graph.node(int(m))
        if mrow is None:
            continue
        lines.append(
            f"- #{m} {mrow['kind']} {mrow['state']}: {_clip(mrow['label'] or '', 200)}"
            + (f" | evidence: {_clip(mrow['evidence'], 300)}" if mrow["evidence"] else "")
        )
    return "\n".join(lines)


def worker_trace(graph: V2Graph, intent_id: int) -> str:
    records = graph.actions(intent_id)
    if not records:
        return f"intent #{intent_id}: no recorded worker actions"
    return "\n".join(
        f"#{intent_id}.{a.seq} {a.tool} [{a.status}]: {_clip(a.summary, 300)}" for a in records
    )
