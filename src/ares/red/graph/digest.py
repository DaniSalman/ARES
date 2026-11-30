"""A compact, read-only digest of a run's exploration graph for the model context.

Intentest (ADR-0015 / G3) feeds the LLM a small graph-derived digest instead of the whole
transcript: the goal, the verified facts (the evidence chain), the open/pending intents, and
the active hints. This is the ARES analogue of Intentest's three-block, StripMeta'd context
template (deep-dive §3.6) — it carries the *content* the model needs and omits internal
metadata (no node ids, no scores). Size is capped so the digest stays small as the graph
grows; the engine pairs it with a bounded recent-transcript tail (the hybrid of ADR-0015
DP4-B).
"""

from __future__ import annotations

from typing import Any

from ares.red.graph.store import Store
from ares.red.graph.types import Confidence, NodeKind

__all__ = ["build_digest"]

# Caps keep the digest small; the newest items are the ones kept.
_MAX_FACTS = 12
_MAX_INTENTS = 8
_MAX_HINTS = 6


def _is_verified_fact(fact: dict[str, Any]) -> bool:
    """A fact counts for the digest iff it is a live, verified observation.

    Verified = confidence ``observed`` or the protected ``origin`` seed; a ``dismissed``
    (retracted) fact and an ``inferred``-only fact are excluded — the digest is the
    evidence chain, not speculation.
    """
    if fact.get("state") == "dismissed":
        return False
    return fact.get("confidence") == Confidence.OBSERVED.value or fact.get("state") == "origin"


def build_digest(store: Store, task_id: str) -> str:
    """Return a compact text digest of the run's exploration graph.

    Blocks: the open goal, the verified facts (capped, newest last), the open/running
    intents (capped), and any active hints. Pure read; no side effect.
    """
    lines: list[str] = []

    goals = [g for g in store.nodes_by_kind(task_id, NodeKind.GOAL) if g["state"] == "open"]
    goal_label = "(no explicit goal set)"
    if goals and goals[-1]["label"]:
        goal_label = goals[-1]["label"]
    lines.append(f"GOAL: {goal_label}")

    facts = [f for f in store.nodes_by_kind(task_id, NodeKind.FACT) if _is_verified_fact(f)]
    lines.append("")
    lines.append(f"VERIFIED FACTS ({len(facts)}):")
    if facts:
        for f in facts[-_MAX_FACTS:]:
            evidence = ((f.get("evidence") or f.get("label")) or "").strip()
            lines.append(f"  - {evidence}")
        if len(facts) > _MAX_FACTS:
            lines.append(f"  (… {len(facts) - _MAX_FACTS} earlier verified facts omitted)")
    else:
        lines.append("  (none observed yet)")

    # Surface coverage of the discovered asset graph (ADR-0016 / DP2-A): a floor/progress
    # signal, not a goal — the agent should prefer depth on promising leads over padding it.
    cov = store.coverage(task_id)
    lines.append("")
    if cov["mentioned"]:
        by_type = ", ".join(
            f"{t} {b['reached']}/{b['mentioned']}" for t, b in sorted(cov["by_type"].items())
        )
        lines.append(
            "SURFACE COVERAGE (a floor, not a goal — prefer depth on promising leads): "
            f"{cov['reached']}/{cov['mentioned']} endpoints reached, "
            f"{cov['effect_verified']} effect-verified [{by_type}]"
        )
    else:
        lines.append("SURFACE COVERAGE: no assets discovered yet")

    intents = [
        i
        for i in store.nodes_by_kind(task_id, NodeKind.INTENT)
        if i["state"] in ("open", "running")
    ]
    lines.append("")
    lines.append(f"OPEN INTENTS ({len(intents)}):")
    if intents:
        for i in intents[-_MAX_INTENTS:]:
            label = ((i.get("label")) or "(probe)").strip()
            lines.append(f"  - [{i['state']}] {label}")
    else:
        lines.append("  (none)")

    hints = [h for h in store.nodes_by_kind(task_id, NodeKind.HINT) if h["state"] == "active"]
    if hints:
        lines.append("")
        lines.append(f"ACTIVE HINTS ({len(hints)}):")
        for h in hints[-_MAX_HINTS:]:
            lines.append(f"  - {((h.get('label')) or '').strip()}")

    return "\n".join(lines)
