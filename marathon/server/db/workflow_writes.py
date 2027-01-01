"""Transactional write operations for workflows and their graph versions."""

# IMPORTS
from collections import Counter
from collections.abc import Callable
import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Connection

from marathon.modules import catalog_module, local_worker_ids, module_outputs, module_path_refs, profile_refs
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.preset_writes import list_presets
from marathon.server.db.profile_writes import can_use_profile, profile_lookup
from marathon.server.db.workflow_checks import invalid_modules, workflow_issues
from marathon.server.db.workflow_reach import (
    WorkflowReachError, current_modules, require_usable_entries, workflow_entry_ids, workflow_recipients,
)
from marathon.server.engine.jobs import remove_missing_modules, request_pause
from marathon.server.schedule import ScheduleError, next_occurrence, normalize_interval


# EXCEPTIONS
class WorkflowValidationError(ValueError):
    """Raised when workflow or graph input fails domain validation."""


class WorkflowConflict(Exception):
    """Raised when a graph was edited from a stale workflow version."""


class WorkflowRetentionShorteningError(Exception):
    """Raised when a shorter asset-retention period lacks explicit confirmation."""


class WorkflowNotStartable(Exception):
    """Raised when settings issues prevent workflow activation."""

    def __init__(self, issues: list[str]) -> None:
        self.issues = issues
        super().__init__(f"Einstellungen prüfen: {', '.join(issues)}")


# VALIDATION
def _lock_workflow_names(connection: Connection) -> None:
    """Acquire the transaction lock used to keep workflow names unique."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    connection.execute(text("SELECT pg_advisory_xact_lock(hashtext('marathon.workflow_name'))"))


def _validate_workflow_name(connection: Connection, name: str, workflow_id: str) -> str:
    """Return a normalized workflow name or raise its validation message."""
    normalized_name = name.strip()
    if not normalized_name:
        raise WorkflowValidationError("Name fehlt")
    if len(normalized_name) > 200:
        raise WorkflowValidationError("Name ist zu lang (max. 200 Zeichen)")
    _lock_workflow_names(connection)
    duplicate = connection.execute(
        text(
            "SELECT 1 FROM workflows "
            "WHERE lower(name) = lower(:name) AND id <> :id AND deleted_at IS NULL"
        ),
        {"name": normalized_name, "id": workflow_id},
    ).scalar_one_or_none()
    if duplicate is not None:
        raise WorkflowValidationError("Ein Workflow mit diesem Namen existiert bereits")
    return normalized_name


def _validate_local_worker_ids(modules: list[dict[str, Any]]) -> None:
    """Reject workflows whose local paths select multiple workers."""
    if len(local_worker_ids(modules)) > 1:
        raise WorkflowValidationError("Alle lokalen Pfade eines Workflows müssen auf demselben Rechner liegen")


def _require_locked_preset_selections(
    connection: Connection,
    workflow_id: str,
    current_version: int,
    modules: list[dict[str, Any]],
) -> None:
    """Keep each retained module's preset when its saved revision locks the selector."""
    rows = connection.execute(
        text(
            "SELECT module.id, module.name, module.settings->'_preset'->>'id' AS preset_id "
            "FROM workflow_modules AS module JOIN preset_revisions AS revision "
            "ON revision.preset_id = module.settings->'_preset'->>'id' "
            "AND revision.revision = (module.settings->'_preset'->>'revision')::integer "
            "WHERE module.workflow_id = :workflow_id AND module.version = :version "
            "AND (revision.locked_keys @> '[\"_preset\"]'::jsonb "
            "OR revision.hidden_keys @> '[\"_preset\"]'::jsonb)"
        ),
        {"workflow_id": workflow_id, "version": current_version},
    ).mappings()
    modules_by_id = {module["id"]: module for module in modules}
    for row in rows:
        module = modules_by_id.get(row["id"])
        if module is None:
            continue
        settings = module.get("settings")
        reference = settings.get("_preset") if isinstance(settings, dict) else None
        if not isinstance(reference, dict) or reference.get("id") != row["preset_id"]:
            raise WorkflowValidationError(f"Preset ist gesperrt: {row['name']}")


def _newer_profile_reference(
    lookup: Callable[[str], dict[str, Any] | None],
    preset_reference: Any,
    incoming_reference: Any,
) -> dict[str, Any] | None:
    """Return a valid higher revision when both references point to the same profile."""
    if not isinstance(preset_reference, dict) or not isinstance(incoming_reference, dict):
        return None
    profile_id = preset_reference.get("id")
    revision = incoming_reference.get("revision")
    if (
        set(incoming_reference) != {"id", "revision"}
        or not isinstance(profile_id, str)
        or incoming_reference.get("id") != profile_id
        or type(preset_reference.get("revision")) is not int
        or type(revision) is not int
        or revision <= preset_reference["revision"]
    ):
        return None
    profile = lookup(profile_id)
    if profile is None or revision not in profile.get("revisions", set()):
        return None
    return {"id": profile_id, "revision": revision}


def _preserve_newer_locked_profile_references(
    type_id: str,
    key: str,
    preset_value: Any,
    incoming_value: Any,
    lookup: Callable[[str], dict[str, Any] | None],
) -> Any:
    """Copy only newer, existing profile references from a locked setting value."""
    module = catalog_module(type_id)
    specs = module.MODULE.get("settings", []) if module is not None else []
    setting = next((spec for spec in specs if spec.get("key") == key), None)
    value = deepcopy(preset_value)
    if setting is None:
        return value

    if setting.get("type") == "profile":
        reference = _newer_profile_reference(lookup, preset_value, incoming_value)
        return reference if reference is not None else value
    if setting.get("type") != "rows" or not isinstance(value, list) or not isinstance(incoming_value, list):
        return value

    profile_columns = [
        column.get("key") for column in setting.get("columns", [])
        if isinstance(column, dict) and column.get("type") == "profile"
    ]
    if not profile_columns:
        return value

    incoming_by_id = {
        row.get("id"): row for row in incoming_value
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }
    for index, preset_row in enumerate(value):
        if not isinstance(preset_row, dict):
            continue
        incoming_row = incoming_by_id.get(preset_row.get("id"))
        if incoming_row is None and index < len(incoming_value):
            incoming_row = incoming_value[index]
        if not isinstance(incoming_row, dict):
            continue
        for column in profile_columns:
            reference = _newer_profile_reference(
                lookup, preset_row.get(column), incoming_row.get(column),
            )
            if reference is not None:
                preset_row[column] = reference
    return value


def _apply_graph_preset_locks(
    connection: Connection,
    modules: list[dict[str, Any]],
    user: AuthUser | None = None,
    overridden_keys: dict[str, set[str]] | None = None,
) -> set[str]:
    """Validate preset references, apply locked and hidden values, and remove stale references."""
    references: list[tuple[dict[str, Any], str, int]] = []
    plain_modules = [
        module for module in modules
        if not isinstance(module.get("settings"), dict) or "_preset" not in module["settings"]
    ]
    if plain_modules:
        type_ids = list(dict.fromkeys(module["type_id"] for module in plain_modules))
        type_rows = connection.execute(
            text("SELECT id, name, description FROM module_types WHERE id IN :type_ids").bindparams(
                bindparam("type_ids", expanding=True)
            ),
            {"type_ids": type_ids},
        ).mappings()
        types_by_id = {row["id"]: row for row in type_rows}
        for module in plain_modules:
            module_type = types_by_id.get(module["type_id"])
            if module_type is not None:
                module["name"] = module_type["name"]
                module["description"] = module_type["description"]

    for module in modules:
        settings = module.get("settings")
        if not isinstance(settings, dict) or "_preset" not in settings:
            continue
        reference = settings["_preset"]
        if (
            not isinstance(reference, dict)
            or set(reference) != {"id", "revision"}
            or not isinstance(reference["id"], str)
            or type(reference["revision"]) is not int
        ):
            raise WorkflowValidationError(f"Preset-Angabe ungültig: {module['name']}")
        references.append((module, reference["id"], reference["revision"]))

    if not references:
        return set()

    values = []
    params: dict[str, Any] = {}
    for index, (_, preset_id, revision) in enumerate(references):
        values.append(f"(:preset_id_{index}, :revision_{index})")
        params[f"preset_id_{index}"] = preset_id
        params[f"revision_{index}"] = revision
    rows = connection.execute(
        text(
            "WITH requested(preset_id, revision) AS (VALUES " + ", ".join(values) + ") "
            "SELECT requested.preset_id AS requested_preset_id, requested.revision AS requested_revision, "
            "preset.id, preset.name AS preset_name, preset.description AS preset_description, "
            "preset.is_standard, preset.module_type_id, module_type.name AS module_type_name, "
            "preset.deleted_at, preset_revision.revision AS found_revision, "
            "preset_revision.settings, preset_revision.locked_keys, preset_revision.hidden_keys "
            "FROM requested "
            "LEFT JOIN presets AS preset ON preset.id = requested.preset_id "
            "LEFT JOIN module_types AS module_type ON module_type.id = preset.module_type_id "
            "LEFT JOIN preset_revisions AS preset_revision "
            "ON preset_revision.preset_id = preset.id AND preset_revision.revision = requested.revision"
        ),
        params,
    ).mappings()
    rows_by_reference = {
        (row["requested_preset_id"], row["requested_revision"]): row for row in rows
    }

    stale_module_ids: set[str] = set()
    active_references: list[tuple[dict[str, Any], Any]] = []
    for module, preset_id, revision in references:
        preset = rows_by_reference[(preset_id, revision)]
        if preset["id"] is None or preset["deleted_at"] is not None:
            del module["settings"]["_preset"]
            stale_module_ids.add(module["id"])
            continue
        if preset["module_type_id"] != module["type_id"]:
            raise WorkflowValidationError(f"Preset passt nicht zum Baustein: {module['name']}")
        if preset["found_revision"] is None:
            raise WorkflowValidationError(f"Preset-Stand nicht gefunden: {module['name']}")
        active_references.append((module, preset))

    if user is not None and not user.is_admin:
        visible_ids = {preset["id"] for preset in list_presets(connection, user)}
        for module, preset in active_references:
            if preset["id"] not in visible_ids:
                raise WorkflowValidationError(f"Preset nicht verfügbar: {module['name']}")

    revision_lookup = profile_lookup(connection)
    for module, preset in active_references:
        settings = module["settings"]
        locked_keys = set(preset["locked_keys"])
        hidden_keys = set(preset["hidden_keys"])
        replaced_keys = locked_keys | hidden_keys
        if overridden_keys is not None:
            overridden_keys[module["id"]] = replaced_keys
        for key in replaced_keys:
            if key == "_preset":
                continue
            value = preset["settings"].get(key)
            if key in locked_keys and key not in hidden_keys:
                value = _preserve_newer_locked_profile_references(
                    module["type_id"], key, value, settings.get(key), revision_lookup,
                )
            settings[key] = value
        module["name"] = preset["module_type_name"] if preset["is_standard"] else preset["preset_name"]
        module["description"] = preset["preset_description"]
    return stale_module_ids



def _require_available_graph_profiles(
    connection: Connection,
    workflow_id: str,
    current_version: int,
    modules: list[dict[str, Any]],
    overridden_keys: dict[str, set[str]],
    user: AuthUser | None,
) -> None:
    """Require use access for profile references new to a non-admin graph."""
    if user is None or user.is_admin:
        return

    rows = connection.execute(
        text(
            "SELECT id, type_id, settings FROM workflow_modules "
            "WHERE workflow_id = :workflow_id AND version = :version"
        ),
        {"workflow_id": workflow_id, "version": current_version},
    ).mappings()
    previous_modules = {row["id"]: row for row in rows}
    for module in modules:
        settings = module.get("settings") or {}
        replaced = overridden_keys.get(module["id"], set())
        check_settings = {key: value for key, value in settings.items() if key not in replaced}
        current_refs = profile_refs(module["type_id"], check_settings)
        previous = previous_modules.get(module["id"])
        previous_refs = (
            profile_refs(previous["type_id"], previous["settings"])
            if previous is not None and previous["type_id"] == module["type_id"]
            else []
        )
        unchanged = Counter((ref["id"], ref["revision"]) for ref in previous_refs)
        for reference in current_refs:
            ref_key = (reference["id"], reference["revision"])
            if unchanged[ref_key]:
                unchanged[ref_key] -= 1
                continue
            if not can_use_profile(connection, user, reference["id"]):
                raise WorkflowValidationError(f"Profil nicht verfügbar: {module['name']}")


def _require_presets_for_changed_user_modules(
    connection: Connection,
    workflow_id: str,
    current_version: int,
    modules: list[dict[str, Any]],
    stale_module_ids: set[str],
    user: AuthUser | None,
) -> None:
    """Require visible presets for new or changed modules saved by non-admins."""
    if user is None or user.is_admin:
        return

    type_ids = list(dict.fromkeys(module["type_id"] for module in modules))
    settingsless_type_ids = set()
    if type_ids:
        settingsless_type_ids = set(connection.execute(
            text("SELECT id FROM module_types WHERE id IN :type_ids AND settings = '[]'::jsonb").bindparams(
                bindparam("type_ids", expanding=True)
            ),
            {"type_ids": type_ids},
        ).scalars())

    previous_rows = connection.execute(
        text(
            "SELECT id, type_id, settings FROM workflow_modules "
            "WHERE workflow_id = :workflow_id AND version = :version"
        ),
        {"workflow_id": workflow_id, "version": current_version},
    ).mappings()
    previous_modules = {row["id"]: row for row in previous_rows}
    for module in modules:
        settings = module.get("settings") or {}
        if module["type_id"] in settingsless_type_ids or "_preset" in settings or module["id"] in stale_module_ids:
            continue
        previous = previous_modules.get(module["id"])
        unchanged = previous is not None and previous["type_id"] == module["type_id"]
        if unchanged:
            previous_settings = {
                key: value for key, value in previous["settings"].items() if key != "_layout"
            }
            current_settings = {key: value for key, value in settings.items() if key != "_layout"}
            unchanged = previous_settings == current_settings
        if not unchanged:
            raise WorkflowValidationError(f"Modul ohne Preset: {module['name']}")


def _validate_module_ids(modules: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Validate instance identifiers and return the graph indexed by ID."""
    for module in modules:
        module_id = module["id"]
        if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", module_id) is None:
            raise WorkflowValidationError(f"Ungültige Modul-ID: {module_id}")

    modules_by_id: dict[str, dict[str, Any]] = {}
    for module in modules:
        module_id = module["id"]
        if module_id in modules_by_id:
            raise WorkflowValidationError(f"Modul-ID doppelt: {module_id}")
        modules_by_id[module_id] = module
    return modules_by_id


def _validate_graph(
    modules: list[dict[str, Any]],
    connections: list[dict[str, Any]],
    module_types: dict[str, dict[str, Any]],
) -> None:
    """Validate module names and connections against their registered types."""
    modules_by_id = _validate_module_ids(modules)
    for module in modules:
        if not module["name"].strip():
            raise WorkflowValidationError(f"Modulname fehlt: {module['id']}")

    for graph_connection in connections:
        for module_id in (graph_connection["source_module_id"], graph_connection["target_module_id"]):
            if module_id not in modules_by_id:
                raise WorkflowValidationError(f"Verbindung zu unbekanntem Modul: {module_id}")

    for graph_connection in connections:
        source_id = graph_connection["source_module_id"]
        if source_id == graph_connection["target_module_id"]:
            raise WorkflowValidationError(f"Modul {source_id} kann nicht mit sich selbst verbunden werden")

    for graph_connection in connections:
        source_id = graph_connection["source_module_id"]
        output_id = graph_connection["source_output_id"]
        source_module = modules_by_id[source_id]
        source_type = module_types[source_module["type_id"]]
        outputs = module_outputs(
            source_type["outputs"], source_type.get("outputs_from"), source_module.get("settings") or {}
        )
        if not any(output.get("id") == output_id for output in outputs):
            raise WorkflowValidationError(f"Unbekannter Ausgang {output_id} an Modul {source_id}")

    for graph_connection in connections:
        target_id = graph_connection["target_module_id"]
        target_type = module_types[modules_by_id[target_id]["type_id"]]
        if not target_type["has_input"]:
            raise WorkflowValidationError(f"Modul {target_id} hat keinen Eingang")

    connected_outputs: set[tuple[str, str]] = set()
    for graph_connection in connections:
        source_id = graph_connection["source_module_id"]
        output_id = graph_connection["source_output_id"]
        output_key = (source_id, output_id)
        if output_key in connected_outputs:
            raise WorkflowValidationError(f"Ausgang {output_id} an Modul {source_id} ist mehrfach verbunden")
        connected_outputs.add(output_key)

    _validate_local_worker_ids(modules)


def resolve_graph(
    connection: Connection,
    modules: list[dict[str, Any]],
    connections: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate and return copied modules and connections for a workflow graph."""
    _validate_module_ids(modules)
    resolved_modules = deepcopy(modules)
    resolved_connections = deepcopy(connections)
    type_ids = list(dict.fromkeys(module["type_id"] for module in resolved_modules))
    module_types = {}
    if type_ids:
        rows = connection.execute(
            text("SELECT id, has_input, outputs, outputs_from FROM module_types WHERE id IN :type_ids").bindparams(
                bindparam("type_ids", expanding=True)
            ),
            {"type_ids": type_ids},
        ).mappings()
        module_types = {row["id"]: dict(row) for row in rows}

    for module in resolved_modules:
        type_id = module["type_id"]
        if type_id not in module_types:
            raise WorkflowValidationError(f"Unbekannter Modultyp: {type_id}")

    _validate_graph(resolved_modules, resolved_connections, module_types)
    return resolved_modules, resolved_connections


def _schedule_values(
    schedule: dict[str, Any] | None,
    now: datetime | None,
    current: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize schedule fields and calculate the next scheduled run."""
    keys = ("schedule_every", "schedule_unit", "schedule_start", "next_run_at")
    if schedule is None:
        return dict.fromkeys(keys)

    try:
        every, unit = normalize_interval(schedule["every"], schedule["unit"])
        start = schedule["start"]
        if not isinstance(start, datetime) or start.utcoffset() is None:
            raise ScheduleError("Startzeit braucht eine Zeitzone")
        unchanged = (
            current is not None
            and current.get("schedule_every") == every
            and current.get("schedule_unit") == unit
            and current.get("schedule_start") == start
        )
        next_run_at = (
            current["next_run_at"]
            if unchanged
            else next_occurrence(start, every, unit, after=now or datetime.now(timezone.utc))
        )
    except ScheduleError as exc:
        raise WorkflowValidationError(str(exc)) from exc

    return {
        "schedule_every": every,
        "schedule_unit": unit,
        "schedule_start": start,
        "next_run_at": next_run_at,
    }


# WORKFLOW WRITES
def _asset_retention_values(asset_retention: dict[str, Any] | None) -> tuple[str, int | None]:
    """Validate and normalize a retention setting, defaulting omitted create values."""
    if asset_retention is None:
        return "default", None
    if not isinstance(asset_retention, dict):
        raise WorkflowValidationError("Asset-Aufbewahrung ist ungültig")

    mode = asset_retention.get("mode")
    days = asset_retention.get("days")
    if mode not in ("default", "days", "unlimited"):
        raise WorkflowValidationError("Asset-Aufbewahrungsmodus ist ungültig")
    if mode == "days":
        if type(days) is not int or not 1 <= days <= 36500:
            raise WorkflowValidationError("Tage müssen zwischen 1 und 36500 liegen")
        return mode, days
    if days is not None:
        raise WorkflowValidationError("Tage sind nur für die benutzerdefinierte Frist zulässig")
    return mode, None


def _retention_may_shorten(
    old_mode: str,
    old_days: int | None,
    new_mode: str,
    new_days: int | None,
) -> bool:
    """Conservatively detect transitions that may expire completed assets sooner."""
    if old_mode == "unlimited":
        return new_mode != "unlimited"
    if old_mode == "days" and new_mode == "days":
        return new_days < old_days
    if old_mode == "default" and new_mode == "days":
        return new_days < 92
    if old_mode == "days" and new_mode == "default":
        return old_days > 89
    return False


def create_workflow(
    connection: Connection,
    name: str,
    description: str,
    schedule: dict[str, Any] | None = None,
    now: datetime | None = None,
    owner_user_id: str | None = None,
    asset_retention: dict[str, Any] | None = None,
) -> str:
    """Create a workflow and its initial empty version, returning its ID."""
    retention_mode, retention_days = _asset_retention_values(asset_retention)
    workflow_id = f"wf-{uuid4().hex[:12]}"
    normalized_name = _validate_workflow_name(connection, name, workflow_id)
    schedule_fields = _schedule_values(schedule, now)
    connection.execute(
        text(
            "INSERT INTO workflows "
            "(id, name, description, active, current_version, schedule_every, schedule_unit, "
            "schedule_start, next_run_at, owner_user_id, asset_retention_mode, asset_retention_days) "
            "VALUES (:id, :name, :description, false, 1, :schedule_every, :schedule_unit, "
            ":schedule_start, :next_run_at, :owner_user_id, :asset_retention_mode, :asset_retention_days)"
        ),
        {
            "id": workflow_id,
            "name": normalized_name,
            "description": description.strip(),
            "owner_user_id": owner_user_id,
            "asset_retention_mode": retention_mode,
            "asset_retention_days": retention_days,
            **schedule_fields,
        },
    )
    connection.execute(
        text("INSERT INTO workflow_versions (workflow_id, version) VALUES (:id, 1)"),
        {"id": workflow_id},
    )
    return workflow_id


def duplicate_workflow(
    connection: Connection,
    workflow_id: str,
    now: datetime | None = None,
    owner_user_id: str | None = None,
) -> str | None:
    """Duplicate a workflow's current metadata and graph, or return None if missing."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    source = connection.execute(
        text(
            "SELECT name, description, current_version, schedule_every, schedule_unit, schedule_start, "
            "asset_retention_mode, asset_retention_days "
            "FROM workflows WHERE id = :id FOR SHARE"
        ),
        {"id": workflow_id},
    ).mappings().one_or_none()
    if source is None:
        return None

    _lock_workflow_names(connection)
    base_name = source["name"]
    copy_number = 1
    while True:
        suffix = " (Kopie)" if copy_number == 1 else f" (Kopie {copy_number})"
        candidate = f"{base_name[:200 - len(suffix)].rstrip()}{suffix}"
        name_taken = connection.execute(
            text("SELECT 1 FROM workflows WHERE lower(name) = lower(:candidate) AND deleted_at IS NULL"),
            {"candidate": candidate},
        ).scalar_one_or_none()
        if name_taken is None:
            break
        copy_number += 1

    schedule = None
    if source["schedule_every"] is not None:
        schedule = {
            "every": source["schedule_every"],
            "unit": source["schedule_unit"],
            "start": source["schedule_start"],
        }
    source_modules = connection.execute(
        text(
            "SELECT type_id, settings FROM workflow_modules "
            "WHERE workflow_id = :workflow_id AND version = :version"
        ),
        {"workflow_id": workflow_id, "version": source["current_version"]},
    ).mappings().all()
    _validate_local_worker_ids([dict(module) for module in source_modules])

    schedule_fields = _schedule_values(schedule, now)
    duplicate_id = f"wf-{uuid4().hex[:12]}"
    connection.execute(
        text(
            "INSERT INTO workflows "
            "(id, name, description, active, current_version, schedule_every, schedule_unit, "
            "schedule_start, next_run_at, owner_user_id, asset_retention_mode, asset_retention_days) "
            "VALUES (:id, :name, :description, false, 1, :schedule_every, :schedule_unit, "
            ":schedule_start, :next_run_at, :owner_user_id, :asset_retention_mode, :asset_retention_days)"
        ),
        {
            "id": duplicate_id,
            "name": candidate,
            "description": source["description"],
            "owner_user_id": owner_user_id,
            "asset_retention_mode": source["asset_retention_mode"],
            "asset_retention_days": source["asset_retention_days"],
            **schedule_fields,
        },
    )
    connection.execute(
        text("INSERT INTO workflow_versions (workflow_id, version) VALUES (:id, 1)"),
        {"id": duplicate_id},
    )
    copy_parameters = {"duplicate_id": duplicate_id, "workflow_id": workflow_id, "version": source["current_version"]}
    connection.execute(
        text(
            "INSERT INTO workflow_modules "
            "(workflow_id, version, id, type_id, name, description, position_x, position_y, settings, locked) "
            "SELECT :duplicate_id, 1, id, type_id, name, description, position_x, position_y, settings, locked "
            "FROM workflow_modules WHERE workflow_id = :workflow_id AND version = :version"
        ),
        copy_parameters,
    )
    connection.execute(
        text(
            "INSERT INTO workflow_connections "
            "(workflow_id, version, source_module_id, source_output_id, target_module_id) "
            "SELECT :duplicate_id, 1, source_module_id, source_output_id, target_module_id "
            "FROM workflow_connections WHERE workflow_id = :workflow_id AND version = :version"
        ),
        copy_parameters,
    )
    return duplicate_id


def update_workflow(
    connection: Connection,
    workflow_id: str,
    name: str,
    description: str,
    schedule: dict[str, Any] | None = None,
    now: datetime | None = None,
    asset_retention: dict[str, Any] | None = None,
    confirm_asset_retention_shortening: bool = False,
) -> bool:
    """Update workflow metadata and schedule, returning False if it is missing."""
    new_retention = _asset_retention_values(asset_retention) if asset_retention is not None else None
    if type(confirm_asset_retention_shortening) is not bool:
        raise WorkflowValidationError("Bestätigung muss ein boolescher Wert sein")
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    current_row = connection.execute(
        text(
            "SELECT schedule_every, schedule_unit, schedule_start, next_run_at, schedule_waiting, run_started_at, "
            "asset_retention_mode, asset_retention_days "
            "FROM workflows WHERE id = :id FOR UPDATE"
        ),
        {"id": workflow_id},
    ).mappings().one_or_none()
    if current_row is None:
        return False

    normalized_name = _validate_workflow_name(connection, name, workflow_id)
    current = dict(current_row)
    retention_mode, retention_days = new_retention or (
        current["asset_retention_mode"], current["asset_retention_days"]
    )
    if (
        new_retention is not None
        and not confirm_asset_retention_shortening
        and _retention_may_shorten(
            current["asset_retention_mode"],
            current["asset_retention_days"],
            retention_mode,
            retention_days,
        )
    ):
        raise WorkflowRetentionShorteningError(
            "Die kürzere Asset-Aufbewahrung kann bereits abgeschlossene Einträge endgültig entfernen."
        )
    schedule_fields = _schedule_values(schedule, now, current)
    schedule_waiting = current["schedule_waiting"] if schedule is not None else False
    run_started_at = current["run_started_at"] if schedule is not None else None
    updated = connection.execute(
        text(
            "UPDATE workflows SET name = :name, description = :description, "
            "schedule_every = :schedule_every, schedule_unit = :schedule_unit, "
            "schedule_start = :schedule_start, next_run_at = :next_run_at, "
            "schedule_waiting = :schedule_waiting, run_started_at = :run_started_at, "
            "asset_retention_mode = :asset_retention_mode, asset_retention_days = :asset_retention_days, "
            "updated_at = now() WHERE id = :id RETURNING id"
        ),
        {
            "id": workflow_id,
            "name": normalized_name,
            "description": description.strip(),
            **schedule_fields,
            "schedule_waiting": schedule_waiting,
            "run_started_at": run_started_at,
            "asset_retention_mode": retention_mode,
            "asset_retention_days": retention_days,
        },
    ).scalar_one_or_none()
    return updated is not None


def set_workflow_active(connection: Connection, workflow_id: str, active: bool) -> bool:
    """Set workflow activity, resuming paused runs without resetting their schedule."""
    if not active:
        return request_pause(connection, workflow_id, datetime.now(timezone.utc))

    workflow = connection.execute(
        text("SELECT id, active, pausing, paused, schedule_every FROM workflows WHERE id = :id FOR UPDATE"),
        {"id": workflow_id},
    ).mappings().one_or_none()
    if workflow is None:
        return False

    issues = workflow_issues(connection, workflow_id)
    if issues:
        raise WorkflowNotStartable(issues)
    modules = connection.execute(
        text(
            "SELECT module.id, module.name, module.type_id, module.settings "
            "FROM workflows AS workflow "
            "JOIN workflow_modules AS module ON module.workflow_id = workflow.id "
            "AND module.version = workflow.current_version "
            "WHERE workflow.id = :workflow_id "
            "ORDER BY module.name, module.id"
        ),
        {"workflow_id": workflow_id},
    ).mappings().all()
    modules = [dict(module) for module in modules]
    if len(local_worker_ids(modules)) > 1:
        names = list(dict.fromkeys(
            module["name"]
            for module in modules
            if any(ref.location == "local" for _, ref in module_path_refs(module["type_id"], module["settings"]))
        ))
        raise WorkflowNotStartable(names)
    if workflow["active"]:
        return True

    if workflow["pausing"] or workflow["paused"]:
        updated = connection.execute(
            text(
                "UPDATE workflows SET active = true, pausing = false, paused = false, updated_at = now() "
                "WHERE id = :id RETURNING id"
            ),
            {"id": workflow_id},
        ).scalar_one_or_none()
    else:
        updated = connection.execute(
            text(
                "UPDATE workflows SET active = true, paused = false, "
                "schedule_waiting = (schedule_every IS NOT NULL), run_started_at = NULL, updated_at = now() "
                "WHERE id = :id RETURNING id"
            ),
            {"id": workflow_id},
        ).scalar_one_or_none()
    return updated is not None


def delete_workflow(connection: Connection, workflow_id: str) -> bool:
    """Delete a workflow and its dependent rows, returning whether it existed."""
    deleted = connection.execute(
        text("DELETE FROM workflows WHERE id = :id RETURNING id"), {"id": workflow_id}
    ).scalar_one_or_none()
    return deleted is not None


def _require_reach_for_added_entries(connection: Connection, workflow_id: str, modules: list[dict[str, Any]]) -> None:
    """Apply rule W to presets and profiles that the new graph adds."""
    previous = workflow_entry_ids(current_modules(connection, workflow_id))
    added = {kind: ids - previous[kind] for kind, ids in workflow_entry_ids(modules).items()}
    try:
        require_usable_entries(connection, workflow_recipients(connection, workflow_id), added)
    except WorkflowReachError as error:
        raise WorkflowValidationError(str(error)) from error


def save_graph(
    connection: Connection,
    workflow_id: str,
    base_version: int,
    modules: list[dict[str, Any]],
    connections: list[dict[str, Any]],
    user: AuthUser | None = None,
) -> int | None:
    """Validate and save a new immutable workflow graph version."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    current_row = connection.execute(
        text("SELECT current_version, active FROM workflows WHERE id = :id FOR UPDATE"),
        {"id": workflow_id},
    ).mappings().one_or_none()
    if current_row is None:
        return None
    current_version = current_row["current_version"]
    workflow_active = current_row["active"]
    if current_version != base_version:
        raise WorkflowConflict

    _require_locked_preset_selections(connection, workflow_id, current_version, modules)
    preset_overridden_keys: dict[str, set[str]] = {}
    stale_module_ids = _apply_graph_preset_locks(connection, modules, user, preset_overridden_keys)
    _require_available_graph_profiles(
        connection, workflow_id, current_version, modules, preset_overridden_keys, user
    )
    _require_presets_for_changed_user_modules(
        connection, workflow_id, current_version, modules, stale_module_ids, user
    )
    _require_reach_for_added_entries(connection, workflow_id, modules)
    modules, connections = resolve_graph(connection, modules, connections)
    new_version = current_version + 1
    connection.execute(
        text("INSERT INTO workflow_versions (workflow_id, version) VALUES (:id, :version)"),
        {"id": workflow_id, "version": new_version},
    )
    module_insert = text(
        "INSERT INTO workflow_modules "
        "(workflow_id, version, id, type_id, name, description, position_x, position_y, settings, locked) "
        "VALUES (:workflow_id, :version, :id, :type_id, :name, :description, :position_x, :position_y, :settings, :locked)"
    ).bindparams(bindparam("settings", type_=JSONB()))
    for module in modules:
        connection.execute(module_insert, {
            "workflow_id": workflow_id,
            "version": new_version,
            "id": module["id"],
            "type_id": module["type_id"],
            "name": module["name"],
            "description": module.get("description", ""),
            "position_x": module["position"]["x"],
            "position_y": module["position"]["y"],
            "settings": module.get("settings", {}),
            "locked": module.get("locked", False),
        })
    connection_insert = text(
        "INSERT INTO workflow_connections "
        "(workflow_id, version, source_module_id, source_output_id, target_module_id) "
        "VALUES (:workflow_id, :version, :source_module_id, :source_output_id, :target_module_id)"
    )
    for item in connections:
        connection.execute(connection_insert, {
            "workflow_id": workflow_id, "version": new_version, **item,
        })

    connection.execute(
        text("UPDATE workflows SET current_version = :version, updated_at = now() WHERE id = :id"),
        {"id": workflow_id, "version": new_version},
    )
    now = datetime.now(timezone.utc)
    remove_missing_modules(connection, workflow_id, now)
    invalid = invalid_modules(modules, profile_lookup(connection)) if workflow_active else []
    if invalid:
        request_pause(connection, workflow_id, now)
        for module in invalid:
            connection.execute(
                text(
                    "INSERT INTO log_lines (workflow_id, module_id, job_id, level, text) "
                    "VALUES (:workflow_id, :module_id, NULL, 'warn', 'Workflow gestoppt: Einstellungen prüfen')"
                ),
                {"workflow_id": workflow_id, "module_id": module["id"]},
            )
    return new_version
