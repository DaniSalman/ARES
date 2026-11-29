"""Lazy, optional tree-sitter (the pinned ``graph`` extra).

Nothing here imports tree-sitter at module load. :func:`parser_for` returns a parser for a
language or None when the extra (or that grammar) is not installed, and the builder then
uses the lexical extractor. A broken grammar is the same as a missing one.
"""

from __future__ import annotations

import importlib
from typing import Any

# language -> (module, factory function name)
GRAMMARS: dict[str, tuple[str, str]] = {
    "javascript": ("tree_sitter_javascript", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
    "csharp": ("tree_sitter_c_sharp", "language"),
    "java": ("tree_sitter_java", "language"),
    "php": ("tree_sitter_php", "language_php"),
}
_PARSERS: dict[str, Any] = {}
_MISSING = object()


def parser_for(lang: str) -> Any | None:
    """A tree-sitter ``Parser`` for ``lang`` (``tsx`` for .tsx files), else None."""
    cached = _PARSERS.get(lang, _MISSING)
    if cached is not _MISSING:
        return cached
    parser: Any | None = None
    try:
        module, factory = GRAMMARS[lang]
        ts = importlib.import_module("tree_sitter")
        grammar = importlib.import_module(module)
        parser = ts.Parser(ts.Language(getattr(grammar, factory)()))
    except Exception:  # noqa: BLE001 - missing extra, missing grammar or an ABI mismatch
        parser = None
    _PARSERS[lang] = parser
    return parser


def available(lang: str) -> bool:
    return parser_for(lang) is not None


def reset_cache() -> None:
    """Forget the cached parsers (tests that block or restore the extra)."""
    _PARSERS.clear()
