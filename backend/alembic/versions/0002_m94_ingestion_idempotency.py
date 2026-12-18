"""Add idempotency keys for analysis runs and frame detections.

Revision ID: 0002_m94_ingestion_idempotency
Revises: 46104a2c2f07
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_m94_ingestion_idempotency"
down_revision = "46104a2c2f07"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "analysis_runs",
        sa.Column("client_run_key", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_unique_constraint(
        "uq_analysis_runs_client_run_key",
        "analysis_runs",
        ["client_run_key"],
    )
    op.add_column(
        "detections",
        sa.Column("source_record_key", sa.String(length=160), nullable=True),
    )
    op.create_unique_constraint(
        "uq_detections_run_source_record",
        "detections",
        ["analysis_run_id", "source_record_key"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_detections_run_source_record", "detections", type_="unique"
    )
    op.drop_column("detections", "source_record_key")
    op.drop_constraint(
        "uq_analysis_runs_client_run_key", "analysis_runs", type_="unique"
    )
    op.drop_column("analysis_runs", "client_run_key")
