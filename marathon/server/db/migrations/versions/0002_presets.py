"""Add presets to the shared object access system."""

# IMPORTS
from alembic import op
import sqlalchemy as sa


# CONFIG
revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Create presets and allow them in shared object access records."""
    op.create_table(
        "presets",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=sa.text("''::text")),
        sa.Column("owner_user_id", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="presets_pkey"),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], name="fk_presets_owner_user_id_users", ondelete="SET NULL"
        ),
    )

    op.drop_constraint("ck_object_shares_object_type", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_object_type",
        "object_shares",
        "object_type = ANY (ARRAY['workflow'::text, 'macro'::text, 'preset'::text])",
    )
    op.drop_constraint("ck_edit_locks_object_type", "edit_locks", type_="check")
    op.create_check_constraint(
        "ck_edit_locks_object_type",
        "edit_locks",
        "object_type = ANY (ARRAY['workflow'::text, 'macro'::text, 'preset'::text])",
    )

    op.execute(sa.text(
        "CREATE TRIGGER marathon_live_presets_write "
        "AFTER INSERT OR DELETE ON presets FOR EACH ROW "
        "EXECUTE FUNCTION marathon_notify_change()"
    ))
    op.execute(sa.text(
        "CREATE TRIGGER marathon_live_presets_update "
        "AFTER UPDATE ON presets FOR EACH ROW "
        "WHEN (OLD.* IS DISTINCT FROM NEW.*) "
        "EXECUTE FUNCTION marathon_notify_change()"
    ))


def downgrade() -> None:
    """Remove preset data and restore the previous supported object types."""
    for table in ("object_shares", "edit_locks", "object_events"):
        op.execute(sa.text(f"DELETE FROM {table} WHERE object_type = 'preset'"))

    op.execute(sa.text("DROP TRIGGER marathon_live_presets_write ON presets"))
    op.execute(sa.text("DROP TRIGGER marathon_live_presets_update ON presets"))
    op.drop_table("presets")

    op.drop_constraint("ck_object_shares_object_type", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_object_type",
        "object_shares",
        "object_type = ANY (ARRAY['workflow'::text, 'macro'::text])",
    )
    op.drop_constraint("ck_edit_locks_object_type", "edit_locks", type_="check")
    op.create_check_constraint(
        "ck_edit_locks_object_type",
        "edit_locks",
        "object_type = ANY (ARRAY['workflow'::text, 'macro'::text])",
    )
