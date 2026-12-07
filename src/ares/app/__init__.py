"""The ARES talk-to-it app shell (OFFLINE plumbing).

A local FastAPI backend that serves the operator console (``ui/index.html``) and
streams a DESCRIPTIVE offline scenario over a WebSocket, plus a chat
Orchestrator you can talk to. It runs nothing offensive, attacks no target, and
makes no paid LLM calls; the real Red/Blue agent loop is deferred and left
behind clean interfaces as stubs (see :mod:`ares.app.engines`).

Run it with ``ares serve`` (needs the ``app`` extra: ``pip install -e ".[app]"``).
"""

from __future__ import annotations

__all__ = ["create_app"]


def create_app(*args: object, **kwargs: object):  # pragma: no cover - thin re-export
    """Lazily re-export :func:`ares.app.server.create_app`.

    Imported lazily so ``import ares.app`` (e.g. for ``events``/``scenario``)
    does not require FastAPI to be installed.
    """
    from ares.app.server import create_app as _create_app

    return _create_app(*args, **kwargs)
