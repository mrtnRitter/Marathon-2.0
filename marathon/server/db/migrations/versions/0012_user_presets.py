"""Add storage for user preset and profile sharing metadata."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# CONFIG
revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Add defaulted sharing fields and record the grantor of onward shares."""
    for name in ("base_locked_keys", "base_hidden_keys"):
        op.add_column("presets", sa.Column(name, postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    for table, name in (("presets", "can_reshare"), ("presets", "share_blocked"), ("profiles", "can_reshare")):
        op.add_column(table, sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("object_shares", sa.Column("granted_by", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_object_shares_granted_by_users", "object_shares", "users", ["granted_by"], ["id"], ondelete="CASCADE",
    )


def downgrade() -> None:
    """Remove only the columns added by this migration and the grantor foreign key."""
    op.drop_constraint("fk_object_shares_granted_by_users", "object_shares", type_="foreignkey")
    op.drop_column("object_shares", "granted_by")
    op.drop_column("profiles", "can_reshare")
    op.drop_column("presets", "share_blocked")
    op.drop_column("presets", "can_reshare")
    op.drop_column("presets", "base_hidden_keys")
    op.drop_column("presets", "base_locked_keys")
