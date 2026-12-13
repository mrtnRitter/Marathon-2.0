"""Rename persisted module type identifiers."""

# IMPORTS
from alembic import op
import sqlalchemy as sa
from sqlalchemy.engine import Connection


# CONFIG
revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


# STATIC
_MODULE_TYPES = (
    ("qc", "analyse", "QC", "Analyse"),
    ("copy_file", "copy", "Datei kopieren", "Kopieren"),
    ("move_file", "move", "Datei verschieben", "Verschieben"),
    ("delete_file", "delete", "Löschen", "Löschen"),
    ("rename_file", "rename", "Umbenennen", "Umbenennen"),
)


# FUNC
def _replace_worker_values(connection: Connection, source_id: str, target_id: str) -> None:
    """Replace worker module IDs while preserving order and removing duplicates."""
    for column in ("capabilities", "skills"):
        connection.execute(sa.text(
            f"UPDATE workers AS worker SET {column} = ("
            "SELECT COALESCE(jsonb_agg(mapped.value ORDER BY mapped.first_ordinality), '[]'::jsonb) "
            "FROM ("
            "SELECT CASE WHEN item.value = to_jsonb(CAST(:source_id AS text)) THEN to_jsonb(CAST(:target_id AS text)) "
            "ELSE item.value END AS value, MIN(item.ordinality) AS first_ordinality "
            f"FROM jsonb_array_elements(worker.{column}) WITH ORDINALITY AS item(value, ordinality) "
            "GROUP BY 1"
            f") AS mapped) WHERE worker.{column} @> jsonb_build_array(CAST(:source_id AS text))"
        ), {"source_id": source_id, "target_id": target_id})


def _rename_module_type(
    connection: Connection,
    source_id: str,
    target_id: str,
    target_name: str,
) -> None:
    """Move stored references to an existing or copied module type."""
    source = connection.execute(
        sa.text("SELECT name FROM module_types WHERE id = :id"), {"id": source_id}
    ).mappings().one_or_none()
    if source is None:
        connection.execute(
            sa.text("UPDATE jobs SET type_id = :target_id WHERE type_id = :source_id"),
            {"source_id": source_id, "target_id": target_id},
        )
        _replace_worker_values(connection, source_id, target_id)
        return

    target_exists = connection.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM module_types WHERE id = :id)"), {"id": target_id}
    ).scalar_one()
    if target_exists:
        connection.execute(
            sa.text("UPDATE module_types SET name = :name WHERE id = :id"),
            {"id": target_id, "name": target_name},
        )
    else:
        connection.execute(sa.text(
            "INSERT INTO module_types (id, name, category, icon, description, has_input, outputs, settings, "
            "sort_order, execution, outputs_from) "
            "SELECT :target_id, :target_name, category, icon, description, has_input, outputs, settings, "
            "sort_order, execution, outputs_from FROM module_types WHERE id = :source_id"
        ), {"source_id": source_id, "target_id": target_id, "target_name": target_name})

    connection.execute(sa.text(
        "UPDATE workflow_modules SET name = :target_name "
        "WHERE type_id = :source_id AND name = :source_name"
    ), {"source_id": source_id, "source_name": source["name"], "target_name": target_name})
    connection.execute(
        sa.text("UPDATE workflow_modules SET type_id = :target_id WHERE type_id = :source_id"),
        {"source_id": source_id, "target_id": target_id},
    )
    target_has_standard = connection.execute(sa.text(
        "SELECT EXISTS (SELECT 1 FROM presets WHERE module_type_id = :target_id AND is_standard)"
    ), {"target_id": target_id}).scalar_one()
    if target_has_standard:
        connection.execute(sa.text(
            "UPDATE presets SET is_standard = false "
            "WHERE module_type_id = :source_id AND is_standard"
        ), {"source_id": source_id})
    connection.execute(
        sa.text("UPDATE presets SET module_type_id = :target_id WHERE module_type_id = :source_id"),
        {"source_id": source_id, "target_id": target_id},
    )
    connection.execute(
        sa.text("UPDATE jobs SET type_id = :target_id WHERE type_id = :source_id"),
        {"source_id": source_id, "target_id": target_id},
    )
    _replace_worker_values(connection, source_id, target_id)
    connection.execute(sa.text("DELETE FROM module_types WHERE id = :id"), {"id": source_id})


def upgrade() -> None:
    """Rename stored module IDs and their references."""
    connection = op.get_bind()
    for old_id, new_id, _, new_name in _MODULE_TYPES:
        _rename_module_type(connection, old_id, new_id, new_name)


def downgrade() -> None:
    """Restore legacy module IDs, names, and references."""
    connection = op.get_bind()
    for old_id, new_id, old_name, _ in reversed(_MODULE_TYPES):
        _rename_module_type(connection, new_id, old_id, old_name)
