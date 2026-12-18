"""Store versioned camera calibration frames in shared upload storage.

Revision ID: 0004_camera_calibration_assets
Revises: 0003_m10_dashboard_progress
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_camera_calibration_assets"
down_revision = "0003_m10_dashboard_progress"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "camera_calibration_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("camera_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("calibration_version", sa.Integer(), nullable=False),
        sa.Column("storage_provider", sa.String(length=40), nullable=False, server_default="upload_volume"),
        sa.Column("storage_key", sa.Text(), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("frame_width", sa.Integer(), nullable=False),
        sa.Column("frame_height", sa.Integer(), nullable=False),
        sa.Column("fps", sa.Float(), nullable=True),
        sa.Column("frame_index", sa.BigInteger(), nullable=True),
        sa.Column("frame_time_ms", sa.BigInteger(), nullable=True),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("calibration_version >= 1", name="ck_camera_calibration_assets_calibration_version_positive"),
        sa.CheckConstraint("frame_width > 0 AND frame_height > 0", name="ck_camera_calibration_assets_calibration_dimensions_positive"),
        sa.CheckConstraint("size_bytes > 0", name="ck_camera_calibration_assets_calibration_size_positive"),
        sa.ForeignKeyConstraint(["camera_id"], ["cameras.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("camera_id", "calibration_version", name="uq_camera_calibration_version"),
    )
    op.create_index("ix_camera_calibration_camera_created", "camera_calibration_assets", ["camera_id", "created_at"])

    # Pin the calibration used by each dashboard-uploaded analysis run. If a
    # camera is recalibrated later, queued runs still use the exact saved frame
    # dimensions that were current when the video was accepted.
    op.add_column(
        "analysis_runs",
        sa.Column("camera_calibration_asset_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_analysis_runs_calibration_asset",
        "analysis_runs",
        "camera_calibration_assets",
        ["camera_calibration_asset_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_analysis_runs_camera_calibration_asset_id",
        "analysis_runs",
        ["camera_calibration_asset_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_analysis_runs_camera_calibration_asset_id", table_name="analysis_runs")
    op.drop_constraint(
        "fk_analysis_runs_calibration_asset",
        "analysis_runs",
        type_="foreignkey",
    )
    op.drop_column("analysis_runs", "camera_calibration_asset_id")
    op.drop_index("ix_camera_calibration_camera_created", table_name="camera_calibration_assets")
    op.drop_table("camera_calibration_assets")
