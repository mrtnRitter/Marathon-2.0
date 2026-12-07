"""Add workflow pause controls and the cancelled asset status."""

# IMPORTS
from alembic import op
import sqlalchemy as sa


# CONFIG
revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Add workflow control columns and allow cancelled assets."""
    op.drop_constraint("ck_assets_status", "assets", type_="check")
    op.create_check_constraint(
        "ck_assets_status",
        "assets",
        "status = ANY (ARRAY['pending'::text, 'in_progress'::text, 'done'::text, "
        "'failed'::text, 'on_hold'::text, 'cancelled'::text])",
    )
    op.add_column("workflows", sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("workflows", sa.Column("counters_since", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Restore the previous asset statuses and workflow schema."""
    op.execute(sa.text("UPDATE assets SET status = 'failed' WHERE status = 'cancelled'"))
    op.drop_constraint("ck_assets_status", "assets", type_="check")
    op.create_check_constraint(
        "ck_assets_status",
        "assets",
        "status = ANY (ARRAY['pending'::text, 'in_progress'::text, 'done'::text, "
        "'failed'::text, 'on_hold'::text])",
    )
    op.drop_column("workflows", "counters_since")
    op.drop_column("workflows", "paused")
