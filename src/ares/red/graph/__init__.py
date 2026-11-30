"""The Red agent's typed knowledge graph: a durable, dual-graph memory substrate.

A global, deduplicated **asset graph** of discovered targets plus a per-run
**exploration graph** of reasoning (goals, intents, facts, findings, hints),
linked by anchors. This package is clean-room reimplemented in Python from the
ARTEX study; ARES stays MIT. See the ``red-knowledge-graph`` OpenSpec change.

The graph is passive memory: it executes nothing and is not a scope authority
(authorization stays with the GuardedRunner). This module (Round 1) exposes the
pure correctness core — the typed vocabularies, per-kind state machines,
per-type asset identity, and lineage legality — with no I/O. The SQLite store
and confirmation discipline land in later rounds and will extend these exports.
"""

from __future__ import annotations

from ares.red.graph.asset_extract import AssetRegistration, extract_assets, extract_from_url
from ares.red.graph.digest import build_digest
from ares.red.graph.identity import InvalidAsset, natural_key, validate_asset
from ares.red.graph.lineage import IllegalEdge, validate_edge
from ares.red.graph.states import IllegalTransition, legal_states, transition
from ares.red.graph.store import FindingDiscipline, Store, UngroundedIntent
from ares.red.graph.types import (
    AssetType,
    Confidence,
    EdgeRelation,
    NodeKind,
    Verdict,
    VulnClass,
)

__all__ = [
    # types
    "AssetType",
    "Confidence",
    "EdgeRelation",
    "NodeKind",
    "Verdict",
    "VulnClass",
    # states
    "IllegalTransition",
    "legal_states",
    "transition",
    # identity
    "InvalidAsset",
    "natural_key",
    "validate_asset",
    # asset extraction (pure, from an executed probe)
    "AssetRegistration",
    "extract_assets",
    "extract_from_url",
    # lineage
    "IllegalEdge",
    "validate_edge",
    # store (SQLite, I/O edge) + confirmation discipline
    "FindingDiscipline",
    "Store",
    "UngroundedIntent",
    # context digest (read-only, for the loop)
    "build_digest",
]
