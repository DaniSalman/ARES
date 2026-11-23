"""Keep Blue's prompts, tool arguments and code on this host (M1-fix 13, QA-p).

``ares/__init__.py`` forces the LangSmith/LangChain tracing variables off before
anything imports LangChain; :func:`no_langsmith` additionally disables LangSmith
tracing for the enclosed calls (the graph run and each model call), which also
covers a process whose environment was changed after ``ares`` was imported.
Set ``ARES_ALLOW_LANGSMITH=1`` to opt in explicitly.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager


def langsmith_allowed() -> bool:
    return os.environ.get("ARES_ALLOW_LANGSMITH") == "1"


@contextmanager
def no_langsmith() -> Iterator[None]:
    """Disable LangSmith tracing inside the block, unless explicitly allowed."""
    if langsmith_allowed():
        yield
        return
    from langsmith import tracing_context

    with tracing_context(enabled=False):
        yield
