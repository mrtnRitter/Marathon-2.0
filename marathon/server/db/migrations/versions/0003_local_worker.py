"""Add local worker presence tokens and filesystem request storage."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# CONFIG
revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Allow local worker token purposes and create filesystem request storage."""
    op.drop_constraint("ck_worker_ephemeral_tokens_purpose", "worker_ephemeral_tokens", type_="check")
    op.create_check_constraint(
        "ck_worker_ephemeral_tokens_purpose",
        "worker_ephemeral_tokens",
        "purpose = ANY (ARRAY['control_link'::text, 'presence'::text, 'local_link'::text, 'local_session'::text])",
    )
    op.create_table(
        "worker_fs_requests",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("include_files", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("picked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="worker_fs_requests_pkey"),
        sa.ForeignKeyConstraint(
            ["worker_id"], ["workers.id"], name="worker_fs_requests_worker_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_worker_fs_requests_worker_id_created_at",
        "worker_fs_requests",
        ["worker_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """Remove filesystem request storage and restore the prior token purposes."""
    op.drop_index("ix_worker_fs_requests_worker_id_created_at", table_name="worker_fs_requests")
    op.drop_table("worker_fs_requests")
    op.execute(sa.text("DELETE FROM worker_ephemeral_tokens WHERE purpose IN ('local_link', 'local_session')"))
    op.drop_constraint("ck_worker_ephemeral_tokens_purpose", "worker_ephemeral_tokens", type_="check")
    op.create_check_constraint(
        "ck_worker_ephemeral_tokens_purpose",
        "worker_ephemeral_tokens",
        "purpose = ANY (ARRAY['control_link'::text, 'presence'::text])",
    )
