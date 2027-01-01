"""Record asset-retention completion timestamps on terminal status transitions."""

# IMPORTS
from alembic import op


# CONFIG
revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


# FUNC
def upgrade() -> None:
    """Create a trigger that records terminal asset completion transitions."""
    op.execute(
        """
        CREATE FUNCTION marathon_set_asset_retention_finished_at()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $function$
        BEGIN
            IF NEW.status IN ('done', 'failed', 'cancelled') THEN
                IF TG_OP = 'INSERT' THEN
                    NEW.retention_finished_at := statement_timestamp();
                ELSIF OLD.status IN ('done', 'failed', 'cancelled') THEN
                    NEW.retention_finished_at := OLD.retention_finished_at;
                ELSE
                    NEW.retention_finished_at := statement_timestamp();
                END IF;
            ELSE
                NEW.retention_finished_at := NULL;
            END IF;
            RETURN NEW;
        END;
        $function$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER marathon_assets_retention_finished_at
        BEFORE INSERT OR UPDATE OF status ON assets
        FOR EACH ROW
        EXECUTE FUNCTION marathon_set_asset_retention_finished_at();
        """
    )


def downgrade() -> None:
    """Remove the completion trigger and function without changing asset rows."""
    op.execute("DROP TRIGGER marathon_assets_retention_finished_at ON assets")
    op.execute("DROP FUNCTION marathon_set_asset_retention_finished_at()")
