"""Add Release B preset, job progress, and worker skill data."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# CONFIG
revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Add Release B schema and backfill preset shares and worker skills."""
    op.add_column(
        "presets",
        sa.Column(
            "hidden_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "presets",
        sa.Column("is_standard", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column("presets", sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "uq_presets_module_type_standard", "presets", ["module_type_id"], unique=True,
        postgresql_where=sa.text("is_standard"),
    )
    op.create_table(
        "migration_0007_renamed_presets",
        sa.Column("preset_id", sa.Text(), primary_key=True),
    )
    op.execute(sa.text(
        "INSERT INTO migration_0007_renamed_presets (preset_id) "
        "SELECT id FROM presets WHERE lower(name) = 'standard'"
    ))
    op.execute(sa.text(
        "UPDATE presets SET name = 'Standard (bisher)' WHERE lower(name) = 'standard'"
    ))

    op.add_column(
        "preset_revisions",
        sa.Column(
            "hidden_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "job_assets",
        sa.Column("report", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column("job_assets", sa.Column("rate", sa.Float(), nullable=True))
    op.add_column("job_assets", sa.Column("rate_unit", sa.Text(), nullable=True))

    op.create_table(
        "job_progress",
        sa.Column("job_id", sa.Text(), nullable=False),
        sa.Column("done", sa.Float(), nullable=True),
        sa.Column("rate", sa.Float(), nullable=True),
        sa.Column("rate_unit", sa.Text(), nullable=True),
        sa.Column("eta_s", sa.Float(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("job_id", name="job_progress_pkey"),
        sa.ForeignKeyConstraint(
            ["job_id"], ["jobs.id"], name="fk_job_progress_job_id_jobs", ondelete="CASCADE",
        ),
        sa.CheckConstraint("done >= 0 AND done <= 1", name="ck_job_progress_done"),
    )

    op.drop_constraint("ck_object_shares_object_type", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_object_type", "object_shares",
        "object_type = ANY (ARRAY['workflow'::text, 'preset'::text])",
    )

    op.execute(sa.text(
        "INSERT INTO object_shares (object_type, object_id, user_id, access) "
        "SELECT 'preset', id, NULL, 'use' FROM presets "
        "WHERE module_type_id IS NOT NULL AND owner_user_id IS NULL "
        "ON CONFLICT DO NOTHING"
    ))
    op.execute(sa.text(
        "UPDATE workers SET skills = skills || '[\"delete_file\"]'::jsonb "
        "WHERE id = 'server-worker' AND NOT (skills @> '[\"delete_file\"]'::jsonb)"
    ))
    op.execute(sa.text(
        "UPDATE workers SET skills = skills || '[\"transcode\"]'::jsonb "
        "WHERE id = 'server-worker' AND NOT (skills @> '[\"transcode\"]'::jsonb)"
    ))


def downgrade() -> None:
    """Remove Release B data and restore the Release A preset model."""
    op.execute(sa.text(
        "DELETE FROM object_shares WHERE object_type = 'preset' "
        "AND object_id IN (SELECT id FROM presets WHERE is_standard)"
    ))
    op.execute(sa.text("DELETE FROM presets WHERE is_standard"))
    op.execute(sa.text(
        "UPDATE presets SET name = 'Standard' WHERE id IN "
        "(SELECT preset_id FROM migration_0007_renamed_presets)"
    ))
    op.drop_table("migration_0007_renamed_presets")
    op.execute(sa.text("DELETE FROM object_shares WHERE object_type = 'preset'"))
    op.drop_constraint("ck_object_shares_object_type", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_object_type", "object_shares", "object_type = 'workflow'::text",
    )

    op.drop_table("job_progress")
    op.drop_column("job_assets", "rate_unit")
    op.drop_column("job_assets", "rate")
    op.drop_column("job_assets", "report")
    op.drop_column("preset_revisions", "hidden_keys")
    op.drop_index("uq_presets_module_type_standard", table_name="presets")
    op.drop_column("presets", "deleted_at")
    op.drop_column("presets", "is_standard")
    op.drop_column("presets", "hidden_keys")
