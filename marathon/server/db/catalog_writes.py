"""Transactional write operations for module catalog descriptors."""

# IMPORTS
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

from marathon.server.db.preset_writes import _update_current_workflow_modules


# FUNC
def _append_worker_skill(connection: Connection, module_type_id: str) -> None:
    """Append a missing skill without overwriting worker-managed skills."""
    connection.execute(
        text(
            "UPDATE workers SET skills = skills || CAST(:skill AS jsonb) "
            "WHERE id = 'server-worker' AND NOT (skills @> CAST(:skill AS jsonb))"
        ),
        {"skill": json.dumps([module_type_id])},
    )


def _ensure_standard_preset(connection: Connection, spec: dict[str, Any]) -> None:
    """Create or synchronize a standard preset, its revision, and global-use share."""
    settings = {item["key"]: item.get("default") for item in spec["settings"]}
    description = spec.get("description", "") or ""
    preset_id = "ps-" + uuid4().hex[:12]
    created_id = connection.execute(
        text(
            "INSERT INTO presets "
            "(id, name, description, owner_user_id, module_type_id, settings, locked_keys, "
            "hidden_keys, is_standard, revision) "
            "VALUES (:id, :name, :description, NULL, :module_type_id, CAST(:settings AS jsonb), "
            "'[]'::jsonb, '[]'::jsonb, true, 1) "
            "ON CONFLICT (module_type_id) WHERE is_standard DO NOTHING RETURNING id"
        ),
        {
            "id": preset_id, "name": spec["name"], "description": description,
            "module_type_id": spec["id"], "settings": json.dumps(settings),
        },
    ).scalar_one_or_none()
    if created_id is None:
        existing = connection.execute(
            text(
                "SELECT id, name, description FROM presets "
                "WHERE module_type_id = :module_type_id AND is_standard AND deleted_at IS NULL FOR UPDATE"
            ),
            {"module_type_id": spec["id"]},
        ).mappings().one_or_none()
        if existing is None:
            return
        synchronized_name = (
            spec["name"] if existing["name"].strip().casefold() == "standard" else existing["name"]
        )
        synchronized_description = existing["description"] or description
        if existing["name"] != synchronized_name or existing["description"] != synchronized_description:
            connection.execute(
                text(
                    "UPDATE presets SET name = :name, description = :description, updated_at = now() "
                    "WHERE id = :preset_id"
                ),
                {"preset_id": existing["id"], "name": synchronized_name, "description": synchronized_description},
            )
            _update_current_workflow_modules(
                connection, existing["id"], synchronized_name, synchronized_description,
            )
        return

    connection.execute(
        text(
            "INSERT INTO preset_revisions "
            "(preset_id, revision, settings, locked_keys, hidden_keys) "
            "VALUES (:preset_id, 1, CAST(:settings AS jsonb), '[]'::jsonb, '[]'::jsonb)"
        ),
        {"preset_id": created_id, "settings": json.dumps(settings)},
    )
    connection.execute(
        text(
            "INSERT INTO object_shares (object_type, object_id, user_id, access) "
            "VALUES ('preset', :preset_id, NULL, 'use') ON CONFLICT DO NOTHING"
        ),
        {"preset_id": created_id},
    )


def sync_module_types(connection: Connection, specs: list[dict[str, Any]]) -> int:
    """Insert or update catalog entries and synchronize new worker skills and presets."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    insert_statement = text(
        "INSERT INTO module_types "
        "(id, name, category, icon, description, has_input, outputs, settings, sort_order, execution, outputs_from) "
        "VALUES (:id, :name, :category, :icon, :description, :has_input, :outputs, :settings, :sort_order, :execution, :outputs_from) "
        "ON CONFLICT (id) DO NOTHING RETURNING id"
    ).bindparams(
        bindparam("outputs", type_=JSONB), bindparam("settings", type_=JSONB),
        bindparam("outputs_from", type_=JSONB(none_as_null=True)),
    )
    update_statement = text(
        "UPDATE module_types SET name = :name, category = :category, icon = :icon, "
        "description = :description, has_input = :has_input, outputs = :outputs, "
        "settings = :settings, sort_order = :sort_order, execution = :execution, outputs_from = :outputs_from "
        "WHERE id = :id"
    ).bindparams(
        bindparam("outputs", type_=JSONB), bindparam("settings", type_=JSONB),
        bindparam("outputs_from", type_=JSONB(none_as_null=True)),
    )
    for spec in specs:
        values = {**spec, "execution": spec.get("execution", "none"), "outputs_from": spec.get("outputs_from")}
        inserted_id = connection.execute(insert_statement, values).scalar_one_or_none()
        if inserted_id is None:
            connection.execute(update_statement, values)
        elif values["execution"] == "worker" or values["id"] == "watchfolder":
            _append_worker_skill(connection, values["id"])
        if spec["settings"]:
            _ensure_standard_preset(connection, spec)
    return len(specs)
