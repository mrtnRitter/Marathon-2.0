"""Add paged watchfolder scan state."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# CONFIG
revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Replace scan results with persistent paged-scan state."""
    op.execute(sa.text("DELETE FROM worker_scan_requests"))
    op.drop_column("worker_scan_requests", "result")
    op.add_column(
        "worker_scan_requests",
        sa.Column("scan_no", sa.BigInteger(), sa.Identity(always=False), nullable=False),
    )
    op.add_column(
        "worker_scan_requests",
        sa.Column("scan_state", sa.Text(), nullable=False, server_default=sa.text("'pending'")),
    )
    op.add_column(
        "worker_scan_requests",
        sa.Column("next_seq", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column(
        "worker_scan_requests",
        sa.Column("last_heartbeat_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_unique_constraint(
        "uq_worker_scan_requests_scan_no", "worker_scan_requests", ["scan_no"],
    )
    op.create_check_constraint(
        "ck_worker_scan_requests_scan_state", "worker_scan_requests",
        "scan_state IN ('pending', 'running', 'completed', 'aborted')",
    )

    op.add_column(
        "watch_files",
        sa.Column("last_scan_no", sa.BigInteger(), nullable=True),
    )
    op.create_index(
        "ix_watch_files_workflow_module_last_scan_no", "watch_files",
        ["workflow_id", "module_id", "last_scan_no"], unique=False,
    )
    op.add_column(
        "watch_modules",
        sa.Column("run_new_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )


def downgrade() -> None:
    """Remove paged-scan state and restore the previous request schema."""
    op.execute(sa.text("DELETE FROM worker_scan_requests"))
    op.drop_column("watch_modules", "run_new_count")
    op.drop_index("ix_watch_files_workflow_module_last_scan_no", table_name="watch_files")
    op.drop_column("watch_files", "last_scan_no")
    op.drop_constraint(
        "ck_worker_scan_requests_scan_state", "worker_scan_requests", type_="check",
    )
    op.drop_constraint(
        "uq_worker_scan_requests_scan_no", "worker_scan_requests", type_="unique",
    )
    op.drop_column("worker_scan_requests", "last_heartbeat_at")
    op.drop_column("worker_scan_requests", "next_seq")
    op.drop_column("worker_scan_requests", "scan_state")
    op.drop_column("worker_scan_requests", "scan_no")
    op.add_column(
        "worker_scan_requests",
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
