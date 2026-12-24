"""Add the reshare access level for preset and profile grants."""

# IMPORTS
from alembic import op
import sqlalchemy as sa


# CONFIG
revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Expand the access check and migrate grants enabled for onward sharing."""
    op.drop_constraint("ck_object_shares_access", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_access",
        "object_shares",
        "access = ANY (ARRAY['view'::text, 'use'::text, 'edit'::text, 'reshare'::text])",
    )
    op.execute(sa.text(
        "UPDATE object_shares AS share SET access = 'reshare' "
        "FROM presets AS object WHERE share.object_type = 'preset' "
        "AND share.object_id = object.id AND object.can_reshare"
    ))
    op.execute(sa.text(
        "UPDATE object_shares AS share SET access = 'reshare' "
        "FROM profiles AS object WHERE share.object_type = 'profile' "
        "AND share.object_id = object.id AND object.can_reshare"
    ))
    op.drop_column("profiles", "can_reshare")
    op.drop_column("presets", "can_reshare")


def downgrade() -> None:
    """Restore legacy flags for objects with reshare grants and narrow the check."""
    op.add_column("presets", sa.Column("can_reshare", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("profiles", sa.Column("can_reshare", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute(sa.text(
        "UPDATE presets AS object SET can_reshare = true "
        "WHERE EXISTS (SELECT 1 FROM object_shares AS share "
        "WHERE share.object_type = 'preset' AND share.object_id = object.id AND share.access = 'reshare')"
    ))
    op.execute(sa.text(
        "UPDATE profiles AS object SET can_reshare = true "
        "WHERE EXISTS (SELECT 1 FROM object_shares AS share "
        "WHERE share.object_type = 'profile' AND share.object_id = object.id AND share.access = 'reshare')"
    ))
    op.execute(sa.text("UPDATE object_shares SET access = 'use' WHERE access = 'reshare'"))
    op.drop_constraint("ck_object_shares_access", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_access",
        "object_shares",
        "access = ANY (ARRAY['view'::text, 'use'::text, 'edit'::text])",
    )
