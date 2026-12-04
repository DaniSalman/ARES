"""Derived experiment store (add-agentops-devsecops-deploy 3.3, ``[store]`` extra).

A SQLite (or any SQLAlchemy URL) database with ``experiments`` and ``runs`` tables,
created by an Alembic migration (``ares db upgrade``) and filled from run records
(``ares db import runs.jsonl``). The JSONL files stay the source of truth: every
``runs`` row keeps its record's JSON line byte-for-byte, and the database can be
deleted and rebuilt from them at any time.
"""

from __future__ import annotations

DEFAULT_URL = "sqlite:///eval-out/ares.db"


class StoreUnavailable(RuntimeError):
    """The ``[store]`` extra (SQLAlchemy, Alembic) is not installed."""


class StoreConflict(RuntimeError):
    """A re-import carries a changed record for a run_id already stored."""

    def __init__(self, run_ids: list[str]) -> None:
        self.run_ids = run_ids
        shown = ", ".join(run_ids[:5]) + (" ..." if len(run_ids) > 5 else "")
        super().__init__(f"{len(run_ids)} stored run(s) differ from the file ({shown}); "
                         "re-run with --replace to overwrite them")
