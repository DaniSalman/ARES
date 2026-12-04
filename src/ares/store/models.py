"""ORM tables: ``experiments`` (one per comparable configuration) and ``runs``."""

from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Experiment(Base):
    """Runs that share a commit, configuration identity, budget, model and temperature."""

    __tablename__ = "experiments"
    __table_args__ = (UniqueConstraint("commit", "config_identity", "budget_hash", "model",
                                       "temperature", name="uq_experiment_identity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    commit: Mapped[str] = mapped_column(String(64))
    config_identity: Mapped[str] = mapped_column(String(255))
    budget_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    budget_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str] = mapped_column(String(255))
    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Earliest event start / latest event end over the runs' traces (epoch seconds).
    started_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    finished_at: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_path: Mapped[str] = mapped_column(Text)


class Run(Base):
    __tablename__ = "runs"

    run_id: Mapped[str] = mapped_column(String(512), primary_key=True)
    experiment_id: Mapped[int] = mapped_column(ForeignKey("experiments.id"), index=True)
    case_id: Mapped[str] = mapped_column(String(128), index=True)
    arm: Mapped[str] = mapped_column(String(128), index=True)
    split: Mapped[str] = mapped_column(String(16))
    exposure: Mapped[str] = mapped_column(String(16))
    rep: Mapped[int] = mapped_column(Integer)
    stopped_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float)
    strict_fix: Mapped[bool | None] = mapped_column(nullable=True)
    wall_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    record_json: Mapped[str] = mapped_column(Text)  # the JSONL line, byte-for-byte
