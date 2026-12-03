"""Transactional reads and writes for presets."""

# IMPORTS
from typing import Any
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from marathon.server.auth.sessions import AuthUser


# CONFIG
app_name = "marathon-preset-writes"
app_version = "1.0"


# EXCEPTIONS
class PresetValidationError(ValueError):
    """Raised when preset metadata violates the API contract."""


# FUNC
def _preset_rows(connection: Connection, user: AuthUser) -> list[dict[str, Any]]:
    """Load all presets for admins or only the user's own presets."""
    owner_filter = "" if user.is_admin else "WHERE preset.owner_user_id = :owner_user_id"
    parameters = {} if user.is_admin else {"owner_user_id": user.id}
    rows = connection.execute(
        text(
            "SELECT preset.id, preset.name, preset.description, preset.updated_at, "
            "owner.id AS owner_id, owner.email AS owner_email, "
            "owner.display_name AS owner_display_name "
            "FROM presets AS preset "
            "LEFT JOIN users AS owner ON owner.id = preset.owner_user_id "
            f"{owner_filter}"
        ),
        parameters,
    ).mappings()
    return [dict(row) for row in rows]


def _preset_entry(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a database row into the public preset list entry."""
    owner = None
    if row["owner_id"] is not None:
        owner = {
            "id": row["owner_id"],
            "email": row["owner_email"],
            "display_name": row["owner_display_name"],
        }
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "owner": owner,
        "updated_at": row["updated_at"].isoformat(),
    }


def list_presets(connection: Connection, user: AuthUser) -> list[dict[str, Any]]:
    """List owned presets or all presets for admins, sorted by name and ID."""
    entries = [_preset_entry(row) for row in _preset_rows(connection, user)]
    return sorted(entries, key=lambda entry: (entry["name"].casefold(), entry["id"]))


def create_preset(
    connection: Connection,
    user: AuthUser,
    name: str,
    description: str,
) -> dict[str, Any]:
    """Create a private preset and return its visible list entry."""
    cleaned_name = name.strip()
    cleaned_description = description.strip()
    if not cleaned_name:
        raise PresetValidationError("Name fehlt")
    if len(cleaned_name) > 100:
        raise PresetValidationError("Name ist zu lang (max. 100 Zeichen)")
    if len(cleaned_description) > 2000:
        raise PresetValidationError("Beschreibung ist zu lang (max. 2000 Zeichen)")

    preset_id = "ps-" + uuid4().hex[:12]
    owner_user_id = None if user.is_admin else user.id
    row = connection.execute(
        text(
            "INSERT INTO presets (id, name, description, owner_user_id) "
            "VALUES (:id, :name, :description, :owner_user_id) "
            "RETURNING id, name, description, updated_at"
        ),
        {
            "id": preset_id,
            "name": cleaned_name,
            "description": cleaned_description,
            "owner_user_id": owner_user_id,
        },
    ).mappings().one()
    owner = None if owner_user_id is None else {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
    }
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "owner": owner,
        "updated_at": row["updated_at"].isoformat(),
    }
