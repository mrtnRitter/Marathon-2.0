"""Add profiles and immutable profile revisions."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# CONFIG
revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Create profile storage and permit profile access shares."""
    op.create_table(
        "profiles",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("module_type_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("owner_user_id", sa.Text(), nullable=True),
        sa.Column("values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("id", name="profiles_pkey"),
        sa.ForeignKeyConstraint(
            ["module_type_id"], ["module_types.id"], name="fk_profiles_module_type_id_module_types",
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"], ["users.id"], name="fk_profiles_owner_user_id_users", ondelete="SET NULL",
        ),
    )
    op.create_index("ix_profiles_module_type_kind", "profiles", ["module_type_id", "kind"])
    op.create_table(
        "profile_revisions",
        sa.Column("profile_id", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("profile_id", "revision", name="profile_revisions_pkey"),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["profiles.id"], name="fk_profile_revisions_profile_id_profiles", ondelete="CASCADE",
        ),
    )
    op.drop_constraint("ck_object_shares_object_type", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_object_type", "object_shares",
        "object_type = ANY (ARRAY['workflow'::text, 'preset'::text, 'profile'::text])",
    )


def downgrade() -> None:
    """Remove profile storage and restore supported share object types."""
    op.execute(sa.text("DELETE FROM object_shares WHERE object_type = 'profile'"))
    op.drop_constraint("ck_object_shares_object_type", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_object_type", "object_shares",
        "object_type = ANY (ARRAY['workflow'::text, 'preset'::text])",
    )
    op.drop_table("profile_revisions")
    op.drop_index("ix_profiles_module_type_kind", table_name="profiles")
    op.drop_table("profiles")
