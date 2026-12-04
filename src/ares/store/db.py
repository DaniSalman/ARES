"""Alembic wiring: the script location comes from the package, so it works anywhere."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ares.store import DEFAULT_URL, StoreUnavailable

MIGRATIONS = Path(__file__).resolve().parent / "migrations"


def _require() -> None:
    try:
        import alembic  # noqa: F401
        import sqlalchemy  # noqa: F401
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise StoreUnavailable('the store needs the [store] extra: pip install -e ".[store]"'
                               ) from exc


def ensure_sqlite_dir(url: str) -> None:
    """Create the parent directory of a file-backed SQLite URL."""
    prefix = "sqlite:///"
    if url.startswith(prefix) and url[len(prefix):] not in ("", ":memory:"):
        Path(url[len(prefix):]).parent.mkdir(parents=True, exist_ok=True)


def alembic_config(url: str = DEFAULT_URL) -> Any:
    _require()
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def upgrade(url: str = DEFAULT_URL, revision: str = "head") -> None:
    from alembic import command

    ensure_sqlite_dir(url)
    command.upgrade(alembic_config(url), revision)


def downgrade(url: str = DEFAULT_URL, revision: str = "base") -> None:
    from alembic import command

    command.downgrade(alembic_config(url), revision)


def engine(url: str = DEFAULT_URL) -> Any:
    _require()
    from sqlalchemy import create_engine

    ensure_sqlite_dir(url)
    return create_engine(url)
