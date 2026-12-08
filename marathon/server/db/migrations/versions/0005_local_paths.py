"""Add local path metadata and worker scan request storage."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# CONFIG
revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Migrate local paths and add worker scan request storage."""
    op.execute(sa.text(
        "WITH path_settings(type_id, setting_key) AS (VALUES "
        "('watchfolder', 'path'), ('copy_file', 'target'), ('move_file', 'target')) "
        "UPDATE workflow_modules AS module SET settings = jsonb_set( "
        "module.settings, ARRAY[path_settings.setting_key], jsonb_build_object( "
        "'location', CASE WHEN left(regexp_replace("
        "module.settings ->> path_settings.setting_key, "
        "'^[[:space:]]+|[[:space:]]+$', '', 'g'), 2) "
        "= repeat(chr(92), 2) THEN 'network' ELSE 'local' END, "
        "'worker_id', NULL, 'path', regexp_replace(module.settings ->> path_settings.setting_key, '^[[:space:]]+|[[:space:]]+$', '', 'g')), false) "
        "FROM path_settings WHERE module.type_id = path_settings.type_id "
        "AND jsonb_typeof(module.settings -> path_settings.setting_key) = 'string'"
    ))
    op.add_column("assets", sa.Column("locality_worker_id", sa.Text(), nullable=True))
    op.add_column(
        "watch_modules",
        sa.Column("last_new_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.create_table(
        "worker_scan_requests",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("worker_id", sa.Text(), nullable=False),
        sa.Column("workflow_id", sa.Text(), nullable=False),
        sa.Column("module_id", sa.Text(), nullable=False),
        sa.Column("module_name", sa.Text(), nullable=False),
        sa.Column("next_scan_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("picked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="worker_scan_requests_pkey"),
        sa.ForeignKeyConstraint(
            ["worker_id"], ["workers.id"], name="worker_scan_requests_worker_id_fkey", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["workflow_id"], ["workflows.id"], name="worker_scan_requests_workflow_id_fkey", ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_worker_scan_requests_worker_id_created_at",
        "worker_scan_requests",
        ["worker_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_worker_scan_requests_workflow_module",
        "worker_scan_requests",
        ["workflow_id", "module_id"],
        unique=False,
    )
    op.execute(sa.text(
        "UPDATE workers SET skills = skills || '[\"watchfolder\"]'::jsonb "
        "WHERE jsonb_typeof(skills) = 'array' AND NOT (skills ? 'watchfolder')"
    ))


def downgrade() -> None:
    """Remove scan request storage and restore prior path settings."""
    op.execute(sa.text(
        "UPDATE workers SET skills = COALESCE((SELECT jsonb_agg(skill.value ORDER BY skill.ordinality) "
        "FROM jsonb_array_elements(workers.skills) WITH ORDINALITY AS skill(value, ordinality) "
        "WHERE skill.value <> '\"watchfolder\"'::jsonb), '[]'::jsonb) "
        "WHERE jsonb_typeof(skills) = 'array' AND skills ? 'watchfolder'"
    ))
    op.execute(sa.text(
        "WITH path_settings(type_id, setting_key) AS (VALUES "
        "('watchfolder', 'path'), ('copy_file', 'target'), ('move_file', 'target')) "
        "UPDATE workflow_modules AS module SET settings = jsonb_set( "
        "module.settings, ARRAY[path_settings.setting_key], "
        "module.settings -> path_settings.setting_key -> 'path', false) "
        "FROM path_settings WHERE module.type_id = path_settings.type_id "
        "AND jsonb_typeof(module.settings -> path_settings.setting_key) = 'object' "
        "AND jsonb_typeof(module.settings -> path_settings.setting_key -> 'path') = 'string' "
        "AND jsonb_typeof(module.settings -> path_settings.setting_key -> 'worker_id') = 'null' "
        "AND module.settings -> path_settings.setting_key ->> 'location' IN ('network', 'local')"
    ))
    op.drop_index("ix_worker_scan_requests_workflow_module", table_name="worker_scan_requests")
    op.drop_index("ix_worker_scan_requests_worker_id_created_at", table_name="worker_scan_requests")
    op.drop_table("worker_scan_requests")
    op.drop_column("watch_modules", "last_new_count")
    op.drop_column("assets", "locality_worker_id")
