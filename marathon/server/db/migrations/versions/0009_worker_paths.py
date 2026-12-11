"""Add per-worker platform and network path mapping state."""

# IMPORTS
from alembic import op
import sqlalchemy as sa


# CONFIG
revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Add worker platform, path mappings, and share reachability state."""
    op.add_column(
        "workers",
        sa.Column("platform", sa.Text(), nullable=False, server_default=sa.text("''")),
    )
    op.create_table(
        "worker_path_mappings",
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column("share", sa.Text(), nullable=False),
        sa.Column("share_key", sa.Text(), nullable=False),
        sa.Column("local", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["worker_id"], ["workers.id"],
            name="worker_path_mappings_worker_id_fkey", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("worker_id", "share_key", name="worker_path_mappings_pkey"),
    )
    op.create_table(
        "worker_share_reachability",
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column("share_key", sa.Text(), nullable=False),
        sa.Column("reachable", sa.Boolean(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["worker_id"], ["workers.id"],
            name="worker_share_reachability_worker_id_fkey", ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("worker_id", "share_key", name="worker_share_reachability_pkey"),
    )
    op.add_column(
        "worker_fs_requests",
        sa.Column("purpose", sa.Text(), nullable=False, server_default=sa.text("'listing'")),
    )
    op.add_column(
        "worker_fs_requests",
        sa.Column("share_key", sa.Text(), nullable=True),
    )
    op.create_check_constraint(
        "ck_worker_fs_requests_purpose",
        "worker_fs_requests",
        "purpose IN ('listing', 'share_check')",
    )
    op.create_index(
        "uq_worker_fs_requests_share_check",
        "worker_fs_requests",
        ["worker_id", "share_key"],
        unique=True,
        postgresql_where=sa.text("purpose = 'share_check'"),
    )


def downgrade() -> None:
    """Remove worker path mapping state and restore the previous schema."""
    op.drop_index("uq_worker_fs_requests_share_check", table_name="worker_fs_requests")
    op.drop_constraint("ck_worker_fs_requests_purpose", "worker_fs_requests", type_="check")
    op.drop_column("worker_fs_requests", "share_key")
    op.drop_column("worker_fs_requests", "purpose")
    op.drop_table("worker_share_reachability")
    op.drop_table("worker_path_mappings")
    op.drop_column("workers", "platform")
