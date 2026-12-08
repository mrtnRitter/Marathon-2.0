"""Add Release A preset, asset, and module-output metadata."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# CONFIG
revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Add preset revisions, asset origins, and module output descriptors."""
    op.add_column(
        "module_types",
        sa.Column("outputs_from", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.add_column("presets", sa.Column("module_type_id", sa.Text(), nullable=True))
    op.add_column(
        "presets",
        sa.Column(
            "settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "presets",
        sa.Column(
            "locked_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "presets",
        sa.Column("revision", sa.Integer(), nullable=False, server_default=sa.text("1")),
    )
    op.create_foreign_key(
        "fk_presets_module_type_id_module_types", "presets", "module_types",
        ["module_type_id"], ["id"], ondelete="SET NULL",
    )
    op.create_check_constraint("ck_presets_revision", "presets", "revision >= 1")
    op.create_index("ix_presets_module_type_id", "presets", ["module_type_id"], unique=False)

    op.create_table(
        "preset_revisions",
        sa.Column("preset_id", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("locked_keys", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("preset_id", "revision", name="preset_revisions_pkey"),
        sa.ForeignKeyConstraint(
            ["preset_id"], ["presets.id"], name="fk_preset_revisions_preset_id_presets", ondelete="CASCADE",
        ),
    )
    op.execute(sa.text(
        "INSERT INTO preset_revisions (preset_id, revision, settings, locked_keys) "
        "SELECT id, 1, '{}'::jsonb, '[]'::jsonb FROM presets"
    ))

    op.add_column("assets", sa.Column("parent_asset_id", sa.Text(), nullable=True))
    op.add_column("assets", sa.Column("origin_module_id", sa.Text(), nullable=True))
    op.add_column("assets", sa.Column("origin_output_id", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_assets_parent_asset_id_assets", "assets", "assets", ["parent_asset_id"], ["id"], ondelete="SET NULL",
    )
    op.create_index("ix_assets_parent_asset_id", "assets", ["parent_asset_id"], unique=False)
    op.create_index(
        "ix_assets_workflow_origin_module", "assets", ["workflow_id", "origin_module_id"], unique=False,
    )


def downgrade() -> None:
    """Remove Release A preset, asset, and module-output metadata."""
    op.drop_index("ix_assets_workflow_origin_module", table_name="assets")
    op.drop_index("ix_assets_parent_asset_id", table_name="assets")
    op.drop_constraint("fk_assets_parent_asset_id_assets", "assets", type_="foreignkey")
    op.drop_column("assets", "origin_output_id")
    op.drop_column("assets", "origin_module_id")
    op.drop_column("assets", "parent_asset_id")

    op.drop_table("preset_revisions")
    op.drop_index("ix_presets_module_type_id", table_name="presets")
    op.drop_constraint("ck_presets_revision", "presets", type_="check")
    op.drop_constraint("fk_presets_module_type_id_module_types", "presets", type_="foreignkey")
    op.drop_column("presets", "revision")
    op.drop_column("presets", "locked_keys")
    op.drop_column("presets", "settings")
    op.drop_column("presets", "module_type_id")
    op.drop_column("module_types", "outputs_from")
