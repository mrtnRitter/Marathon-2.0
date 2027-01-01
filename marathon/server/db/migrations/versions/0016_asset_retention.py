"""Add workflow asset-retention settings and cleanup markers."""

# IMPORTS
from alembic import op
import sqlalchemy as sa


# CONFIG
revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Add retention settings and safe defaults without dating existing assets."""
    op.add_column(
        "workflows",
        sa.Column("asset_retention_mode", sa.Text(), nullable=False, server_default=sa.text("'default'::text")),
    )
    op.add_column("workflows", sa.Column("asset_retention_days", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_workflows_asset_retention",
        "workflows",
        "(asset_retention_mode = 'days' AND asset_retention_days IS NOT NULL AND asset_retention_days > 0) "
        "OR (asset_retention_mode IN ('default', 'unlimited') AND asset_retention_days IS NULL)",
    )
    op.add_column("assets", sa.Column("retention_finished_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "watch_files",
        sa.Column("retention_purged", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_assets_retention_candidates",
        "assets",
        ["workflow_id", "retention_finished_at", "id"],
        unique=False,
        postgresql_where=sa.text("retention_finished_at IS NOT NULL"),
    )


def downgrade() -> None:
    """Remove retention index, constraint, and columns."""
    op.drop_index("ix_assets_retention_candidates", table_name="assets")
    op.drop_constraint("ck_workflows_asset_retention", "workflows", type_="check")
    op.drop_column("watch_files", "retention_purged")
    op.drop_column("assets", "retention_finished_at")
    op.drop_column("workflows", "asset_retention_days")
    op.drop_column("workflows", "asset_retention_mode")
