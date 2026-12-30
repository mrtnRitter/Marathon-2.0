"""Store a device label for each browser session."""

# IMPORTS
from alembic import op
import sqlalchemy as sa


# CONFIG
revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Add the device label with an empty default for existing sessions."""
    op.add_column("sessions", sa.Column("device_label", sa.Text(), nullable=False, server_default=sa.text("''")))


def downgrade() -> None:
    """Remove the stored device label."""
    op.drop_column("sessions", "device_label")
