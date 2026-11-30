"""Add workflow trash support and restore the watchfolder macro."""

# IMPORTS
from alembic import op
import sqlalchemy as sa


# CONFIG
revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Add workflow deletion timestamps and unarchive watchfolder."""
    op.add_column("workflows", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(sa.text(
        "UPDATE macros SET archived_at = NULL WHERE id = 'watchfolder'"
    ))


def downgrade() -> None:
    """Remove trashed workflows before dropping their deletion timestamps."""
    op.execute(sa.text("""
        DELETE FROM object_shares
        WHERE object_type = 'workflow'
          AND object_id IN (SELECT id FROM workflows WHERE deleted_at IS NOT NULL)
    """))
    op.execute(sa.text("""
        DELETE FROM edit_locks
        WHERE object_type = 'workflow'
          AND object_id IN (SELECT id FROM workflows WHERE deleted_at IS NOT NULL)
    """))
    op.execute(sa.text("DELETE FROM workflows WHERE deleted_at IS NOT NULL"))
    op.drop_column("workflows", "deleted_at")
