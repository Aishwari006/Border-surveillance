"""Add durable processing steps and AI worker heartbeats for M10.

Revision ID: 0003_m10_dashboard_progress
Revises: 0002_m94_ingestion_idempotency
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003_m10_dashboard_progress"
down_revision = "0002_m94_ingestion_idempotency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("analysis_runs", sa.Column("worker_id", sa.String(length=120), nullable=True))
    op.add_column("analysis_runs", sa.Column("worker_heartbeat_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "analysis_run_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("analysis_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_key", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("step_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("progress_percent", sa.Float(), nullable=False, server_default="0"),
        sa.Column("current_value", sa.BigInteger(), nullable=True),
        sa.Column("total_value", sa.BigInteger(), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('pending', 'queued', 'running', 'completed', 'skipped', 'failed')", name="ck_analysis_run_steps_analysis_step_status_valid"),
        sa.CheckConstraint("progress_percent >= 0 AND progress_percent <= 100", name="ck_analysis_run_steps_analysis_step_progress_range"),
        sa.CheckConstraint("step_order >= 0", name="ck_analysis_run_steps_analysis_step_order_nonnegative"),
        sa.ForeignKeyConstraint(["analysis_run_id"], ["analysis_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("analysis_run_id", "step_key", name="uq_analysis_run_steps_run_key"),
    )
    op.create_index("ix_analysis_run_steps_run_order", "analysis_run_steps", ["analysis_run_id", "step_order"])

    op.create_table(
        "worker_nodes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("worker_key", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="idle"),
        sa.Column("current_analysis_run_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("device_info", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("model_manifest", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('idle', 'busy', 'offline')", name="ck_worker_nodes_worker_status_valid"),
        sa.ForeignKeyConstraint(["current_analysis_run_id"], ["analysis_runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("worker_key", name="uq_worker_nodes_worker_key"),
    )
    op.create_index("ix_worker_nodes_status_heartbeat", "worker_nodes", ["status", "last_heartbeat_at"])


def downgrade() -> None:
    op.drop_index("ix_worker_nodes_status_heartbeat", table_name="worker_nodes")
    op.drop_table("worker_nodes")
    op.drop_index("ix_analysis_run_steps_run_order", table_name="analysis_run_steps")
    op.drop_table("analysis_run_steps")
    op.drop_column("analysis_runs", "worker_heartbeat_at")
    op.drop_column("analysis_runs", "worker_id")
