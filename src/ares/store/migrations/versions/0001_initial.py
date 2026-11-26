"""Initial tables: experiments and runs.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "experiments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("commit", sa.String(64), nullable=False),
        sa.Column("config_identity", sa.String(255), nullable=False),
        sa.Column("budget_hash", sa.String(64), nullable=True),
        sa.Column("budget_json", sa.Text(), nullable=True),
        sa.Column("model", sa.String(255), nullable=False),
        sa.Column("temperature", sa.Float(), nullable=True),
        sa.Column("started_at", sa.Float(), nullable=True),
        sa.Column("finished_at", sa.Float(), nullable=True),
        sa.Column("source_path", sa.Text(), nullable=False),
        sa.UniqueConstraint("commit", "config_identity", "budget_hash", "model",
                            "temperature", name="uq_experiment_identity"),
    )
    op.create_table(
        "runs",
        sa.Column("run_id", sa.String(512), primary_key=True),
        sa.Column("experiment_id", sa.Integer(), sa.ForeignKey("experiments.id"),
                  nullable=False),
        sa.Column("case_id", sa.String(128), nullable=False),
        sa.Column("arm", sa.String(128), nullable=False),
        sa.Column("split", sa.String(16), nullable=False),
        sa.Column("exposure", sa.String(16), nullable=False),
        sa.Column("rep", sa.Integer(), nullable=False),
        sa.Column("stopped_by", sa.String(32), nullable=True),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("strict_fix", sa.Boolean(), nullable=True),
        sa.Column("wall_s", sa.Float(), nullable=True),
        sa.Column("record_json", sa.Text(), nullable=False),
    )
    op.create_index("ix_runs_experiment_id", "runs", ["experiment_id"])
    op.create_index("ix_runs_case_id", "runs", ["case_id"])
    op.create_index("ix_runs_arm", "runs", ["arm"])


def downgrade() -> None:
    op.drop_index("ix_runs_arm", table_name="runs")
    op.drop_index("ix_runs_case_id", table_name="runs")
    op.drop_index("ix_runs_experiment_id", table_name="runs")
    op.drop_table("runs")
    op.drop_table("experiments")
