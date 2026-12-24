"""Let only owners and admins share presets and profiles."""

# IMPORTS
from alembic import op
import sqlalchemy as sa


# CONFIG
revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Drop onward grants and the reshare level; standard presets are shared with everyone for use."""
    op.execute(sa.text(
        "DELETE FROM object_shares WHERE object_type IN ('preset', 'profile') AND granted_by IS NOT NULL"
    ))
    op.execute(sa.text("UPDATE object_shares SET access = 'use' WHERE access = 'reshare'"))
    op.execute(sa.text(
        "DELETE FROM object_shares AS share USING presets AS preset "
        "WHERE share.object_type = 'preset' AND share.object_id = preset.id AND preset.is_standard"
    ))
    op.execute(sa.text(
        "INSERT INTO object_shares (object_type, object_id, user_id, access) "
        "SELECT 'preset', id, NULL, 'use' FROM presets WHERE is_standard"
    ))
    op.drop_constraint("fk_object_shares_granted_by_users", "object_shares", type_="foreignkey")
    op.drop_column("object_shares", "granted_by")
    op.drop_constraint("ck_object_shares_access", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_access",
        "object_shares",
        "access = ANY (ARRAY['view'::text, 'use'::text, 'edit'::text])",
    )


def downgrade() -> None:
    """Restore the reshare level and the grantor column without former grants."""
    op.drop_constraint("ck_object_shares_access", "object_shares", type_="check")
    op.create_check_constraint(
        "ck_object_shares_access",
        "object_shares",
        "access = ANY (ARRAY['view'::text, 'use'::text, 'edit'::text, 'reshare'::text])",
    )
    op.add_column("object_shares", sa.Column("granted_by", sa.Text(), nullable=True))
    op.create_foreign_key(
        "fk_object_shares_granted_by_users", "object_shares", "users", ["granted_by"], ["id"], ondelete="CASCADE",
    )
