"""Key-level JSON diffing for ``tamper_exempt`` (spec "Integrity and tamper guard")."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def json_changes(before: Any, after: Any, prefix: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    """Leaf paths that differ between two JSON values (dicts are recursed)."""
    if isinstance(before, dict) and isinstance(after, dict):
        out: list[tuple[str, ...]] = []
        for key in sorted(set(before) | set(after)):
            if key not in before or key not in after:
                out.append((*prefix, key))
            else:
                out += json_changes(before[key], after[key], (*prefix, key))
        return out
    return [] if before == after else [prefix]


def under_key(path: tuple[str, ...], keys: Iterable[str]) -> bool:
    """True if a dotted prefix of ``path`` is one of ``keys`` (e.g. ``dependencies``)."""
    joined = {".".join(path[: i + 1]) for i in range(len(path))}
    return any(k in joined for k in keys)
