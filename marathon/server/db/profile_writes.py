"""Transactional reads and writes for user profiles."""

# IMPORTS
from collections.abc import Callable, Iterable, Mapping
import json
from typing import Any
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from marathon.modules import catalog_module, profile_kinds, validate_module_profile
from marathon.modules._profile_fields import field_errors, prune_values
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.object_access import access_filter_sql, object_access_map


# CONFIG
app_name = "marathon-profile-writes"
app_version = "1.0"


# EXCEPTIONS
class ProfileValidationError(ValueError):
    """Raised when a profile name, kind, or values violate the profile contract."""

    def __init__(self, message: str, errors: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.errors = errors or {}


class ProfileNotFound(LookupError):
    """Raised when a profile or readable profile revision is missing."""


class ProfileForbidden(PermissionError):
    """Raised when the user cannot manage a profile."""


class ProfileConflict(ValueError):
    """Raised when restoring a profile would reuse an active kind-specific name."""


# FUNC
def _profile_entry(row: Mapping[str, Any], effective_access: str | None = None) -> dict[str, Any]:
    """Convert a profile row into the documented API entry."""
    owner = None
    if row["owner_id"] is not None:
        owner = {
            "id": row["owner_id"],
            "email": row["owner_email"],
            "display_name": row["owner_display_name"],
        }
    is_owner = row["owner_id"] is not None and row["owner_id"] == row["viewer_id"]
    can_edit = row["viewer_is_admin"] or is_owner
    can_derive = row["viewer_is_admin"] or is_owner or effective_access == "reshare"
    return {
        "id": row["id"],
        "module_type_id": row["module_type_id"],
        "kind": row["kind"],
        "name": row["name"],
        "owner": owner,
        "revision": row["revision"],
        "values": row["values"],
        "updated_at": row["updated_at"].isoformat(),
        "shared": row["shared"],
        "can_edit": can_edit,
        "can_derive": can_derive,
        "can_share": can_derive,
    }


def _profile_rows(
    connection: Connection,
    user: AuthUser,
    *,
    profile_id: str | None = None,
    module_type_id: str | None = None,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    """Load profile rows visible for use by a user."""
    conditions = [] if include_deleted else ["profile.deleted_at IS NULL"]
    parameters: dict[str, Any] = {"viewer_id": user.id, "viewer_is_admin": user.is_admin}
    if profile_id is not None:
        conditions.append("profile.id = :profile_id")
        parameters["profile_id"] = profile_id
    if module_type_id is not None:
        conditions.append("profile.module_type_id = :module_type_id")
        parameters["module_type_id"] = module_type_id
    if not user.is_admin:
        conditions.append(
            "(profile.owner_user_id = :viewer_id OR EXISTS ("
            "SELECT 1 FROM object_shares AS share WHERE share.object_type = 'profile' "
            "AND share.object_id = profile.id AND share.access IN ('use', 'reshare') "
            "AND (share.user_id = :viewer_id OR share.user_id IS NULL)))"
        )
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = connection.execute(
        text(
            "SELECT profile.id, profile.module_type_id, profile.kind, profile.name, profile.revision, "
            'profile."values", profile.updated_at, profile.owner_user_id AS owner_id, '
            "owner.email AS owner_email, owner.display_name AS owner_display_name, :viewer_id AS viewer_id, "
            ":viewer_is_admin AS viewer_is_admin, "
            "CASE WHEN shares.all_users THEN 'Alle' "
            "WHEN COALESCE(shares.user_count, 0) > 0 THEN shares.user_count::text || ' Nutzer' "
            "ELSE NULL END AS shared "
            "FROM profiles AS profile LEFT JOIN users AS owner ON owner.id = profile.owner_user_id "
            "LEFT JOIN (SELECT object_id, bool_or(user_id IS NULL) AS all_users, count(user_id) AS user_count "
            "FROM object_shares WHERE object_type = 'profile' GROUP BY object_id) AS shares "
            "ON shares.object_id = profile.id "
            f"{where_sql} ORDER BY profile.kind, profile.name, profile.id"
        ),
        parameters,
    ).mappings()
    return [dict(row) for row in rows]


def _lock_profile_display_names(connection: Connection) -> None:
    """Serialize kind-specific name checks and writes across profile transactions."""
    connection.execute(text("SET LOCAL lock_timeout = '10s'"))
    connection.execute(text("SELECT pg_advisory_xact_lock(842672416)"))


def _validate_kind(connection: Connection, module_type_id: str, kind: str) -> dict[str, Any]:
    """Return declared fields after confirming the module and profile kind exist."""
    module_exists = connection.execute(
        text("SELECT EXISTS (SELECT 1 FROM module_types WHERE id = :module_type_id)"),
        {"module_type_id": module_type_id},
    ).scalar_one()
    kinds = profile_kinds(module_type_id) if module_exists else {}
    if kind not in kinds or not callable(getattr(catalog_module(module_type_id), "validate_profile", None)):
        raise ProfileValidationError(f"Unbekannte Profilart: {kind}")
    return kinds[kind]


def _normalize_and_check_values(
    module_type_id: str, kind: str, values: Mapping[str, Any], fields: list[dict],
) -> tuple[dict[str, Any], dict[str, str]]:
    if module_type_id == "analyse":
        values = {**values, "tool": kind}
    normalized = prune_values(fields, values)
    errors = field_errors(fields, normalized) or validate_module_profile(module_type_id, kind, normalized) or {}
    return normalized, errors


def _validated_values(module_type_id: str, kind: str, values: Mapping[str, Any], fields: list[dict]) -> dict[str, Any]:
    """Prune hidden inputs and report the first validation failure in field order."""
    normalized, errors = _normalize_and_check_values(module_type_id, kind, values, fields)
    if errors:
        labels = {field["key"]: field.get("label", field["key"]) for field in fields}
        key = next((field["key"] for field in fields if field["key"] in errors), next(iter(errors)))
        message = f"{labels.get(key, key)}: {errors[key]}"
        raise ProfileValidationError(message, dict(errors))
    return normalized


def validate_profile_values(
    connection: Connection, module_type_id: str, kind: str, values: Mapping[str, Any],
) -> dict[str, str]:
    """Return creation-time field errors without saving, or raise for an unknown kind."""
    descriptor = _validate_kind(connection, module_type_id, kind)
    _, errors = _normalize_and_check_values(module_type_id, kind, values, descriptor["fields"])
    return errors


def _validate_name(name: str) -> str:
    """Trim and validate a profile name."""
    cleaned = name.strip()
    if not cleaned:
        raise ProfileValidationError("Name fehlt")
    if len(cleaned) > 100:
        raise ProfileValidationError("Name ist zu lang (max. 100 Zeichen)")
    return cleaned


def _name_taken(connection: Connection, kind: str, name: str, profile_id: str | None = None) -> bool:
    """Compare active names using Python casefold semantics."""
    rows = connection.execute(
        text("SELECT id, name FROM profiles WHERE kind = :kind AND deleted_at IS NULL"),
        {"kind": kind},
    ).mappings()
    name_key = name.strip().casefold()
    return any(
        row["id"] != profile_id and row["name"].strip().casefold() == name_key
        for row in rows
    )


def _validate_unique_name(connection: Connection, kind: str, name: str, profile_id: str | None = None) -> None:
    """Reject a name already used by an active profile of this kind."""
    if _name_taken(connection, kind, name, profile_id):
        raise ProfileValidationError(f"Name bereits vergeben: {name}")


def _owned_profile(connection: Connection, user: AuthUser, profile_id: str, *, lock: bool = False) -> dict[str, Any]:
    """Load an active profile and enforce owner/admin management rights."""
    suffix = " FOR UPDATE" if lock else ""
    row = connection.execute(
        text(
            'SELECT id, module_type_id, kind, name, owner_user_id, "values", revision, deleted_at '
            f"FROM profiles WHERE id = :profile_id AND deleted_at IS NULL{suffix}"
        ),
        {"profile_id": profile_id},
    ).mappings().one_or_none()
    if row is None:
        raise ProfileNotFound("Profil nicht gefunden")
    if not user.is_admin and row["owner_user_id"] != user.id:
        raise ProfileForbidden("Nur für Besitzer oder Admins")
    return dict(row)


def _notify_profiles(connection: Connection) -> None:
    """Publish the profile live-channel notification."""
    connection.execute(text("SELECT pg_notify('marathon_changes', 'profiles')"))


def _profile_entries(
    connection: Connection, user: AuthUser, rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert rows with one batched lookup of effective share levels."""
    access_by_id = object_access_map(connection, user, "profile", (row["id"] for row in rows))
    return [_profile_entry(row, access_by_id[row["id"]]) for row in rows]


def list_profiles(
    connection: Connection,
    user: AuthUser,
    module_type_id: str | None = None,
) -> list[dict[str, Any]]:
    """List profiles the user may use, in kind, case-folded name, and ID order."""
    entries = _profile_entries(connection, user, _profile_rows(connection, user, module_type_id=module_type_id))
    return sorted(entries, key=lambda entry: (entry["kind"], entry["name"].casefold(), entry["id"]))


def get_profile(connection: Connection, user: AuthUser, profile_id: str) -> dict[str, Any]:
    """Return a usable profile, hiding profiles the user cannot access."""
    rows = _profile_rows(connection, user, profile_id=profile_id)
    if not rows:
        raise ProfileNotFound("Profil nicht gefunden")
    return _profile_entries(connection, user, rows)[0]


def create_profile(
    connection: Connection,
    user: AuthUser,
    *,
    module_type_id: str,
    kind: str,
    name: str,
    values: dict,
) -> dict[str, Any]:
    """Create an owned profile and immutable first revision in the current transaction."""
    descriptor = _validate_kind(connection, module_type_id, kind)
    cleaned_name = _validate_name(name)
    _lock_profile_display_names(connection)
    _validate_unique_name(connection, kind, cleaned_name)
    normalized = _validated_values(module_type_id, kind, values, descriptor["fields"])
    profile_id = "pf-" + uuid4().hex[:12]
    row = connection.execute(
        text(
            'INSERT INTO profiles (id, module_type_id, kind, name, owner_user_id, "values", revision) '
            "VALUES (:id, :module_type_id, :kind, :name, :owner_user_id, CAST(:values AS jsonb), 1) "
            "RETURNING id"
        ),
        {
            "id": profile_id,
            "module_type_id": module_type_id,
            "kind": kind,
            "name": cleaned_name,
            "owner_user_id": user.id,
            "values": json.dumps(normalized),
        },
    ).mappings().one()
    connection.execute(
        text(
            'INSERT INTO profile_revisions (profile_id, revision, name, "values") '
            "VALUES (:profile_id, 1, :name, CAST(:values AS jsonb))"
        ),
        {"profile_id": row["id"], "name": cleaned_name, "values": json.dumps(normalized)},
    )
    _notify_profiles(connection)
    return get_profile(connection, user, profile_id)


def update_profile(
    connection: Connection,
    user: AuthUser,
    profile_id: str,
    *,
    name: str,
    values: dict,
) -> dict[str, Any]:
    """Update a profile and append a revision only when name or values change."""
    _lock_profile_display_names(connection)
    current = _owned_profile(connection, user, profile_id, lock=True)
    cleaned_name = _validate_name(name)
    descriptor = _validate_kind(connection, current["module_type_id"], current["kind"])
    normalized = _validated_values(current["module_type_id"], current["kind"], values, descriptor["fields"])
    _validate_unique_name(connection, current["kind"], cleaned_name, profile_id)
    if cleaned_name == current["name"] and normalized == current["values"]:
        return get_profile(connection, user, profile_id)

    revision = current["revision"] + 1
    connection.execute(
        text(
            'UPDATE profiles SET name = :name, "values" = CAST(:values AS jsonb), revision = :revision, '
            "updated_at = now() WHERE id = :profile_id"
        ),
        {"name": cleaned_name, "values": json.dumps(normalized), "revision": revision, "profile_id": profile_id},
    )
    connection.execute(
        text(
            'INSERT INTO profile_revisions (profile_id, revision, name, "values") '
            "VALUES (:profile_id, :revision, :name, CAST(:values AS jsonb))"
        ),
        {
            "profile_id": profile_id,
            "revision": revision,
            "name": cleaned_name,
            "values": json.dumps(normalized),
        },
    )
    _notify_profiles(connection)
    return get_profile(connection, user, profile_id)


def delete_profile(connection: Connection, user: AuthUser, profile_id: str) -> None:
    """Move an owned profile to the trash while retaining its revisions."""
    profile = _owned_profile(connection, user, profile_id, lock=True)
    connection.execute(
        text("UPDATE profiles SET deleted_at = now(), updated_at = now() WHERE id = :profile_id"),
        {"profile_id": profile["id"]},
    )
    _notify_profiles(connection)


def _revision_referenced_by_workflow(
    connection: Connection, user: AuthUser, profile_id: str, revision: int,
) -> bool:
    """Return whether a readable workflow's current graph references this profile stand."""
    predicate, parameters = access_filter_sql(user, "workflow", "workflow", "view")
    return connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM workflow_modules AS module "
            "JOIN workflows AS workflow ON workflow.id = module.workflow_id "
            "AND workflow.current_version = module.version "
            "WHERE "
            "jsonb_path_exists(module.settings, '$.**.profile ? (@.id == $id && @.revision == $revision)', "
            "jsonb_build_object('id', CAST(:profile_id AS text), 'revision', CAST(:revision AS integer))) AND "
            f"{predicate})"
        ),
        {**parameters, "profile_id": profile_id, "revision": revision},
    ).scalar_one()


def _revision_referenced_by_visible_preset(
    connection: Connection, user: AuthUser, profile_id: str, revision: int,
) -> bool:
    """Return whether a visible active preset or one of its revisions references this stand."""
    visibility = "TRUE" if user.is_admin else (
        "preset.module_type_id IS NOT NULL AND (preset.owner_user_id = :user_id OR EXISTS ("
        "SELECT 1 FROM object_shares AS share WHERE share.object_type = 'preset' "
        "AND share.object_id = preset.id AND share.access = 'use' "
        "AND (share.user_id = :user_id OR share.user_id IS NULL)))"
    )
    return connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM presets AS preset WHERE preset.deleted_at IS NULL AND "
            f"({visibility}) AND (jsonb_path_exists(preset.settings, "
            "'$.**.profile ? (@.id == $id && @.revision == $revision)', "
            "jsonb_build_object('id', CAST(:profile_id AS text), 'revision', CAST(:revision AS integer))) OR EXISTS ("
            "SELECT 1 FROM preset_revisions AS history WHERE history.preset_id = preset.id AND "
            "jsonb_path_exists(history.settings, "
            "'$.**.profile ? (@.id == $id && @.revision == $revision)', "
            "jsonb_build_object('id', CAST(:profile_id AS text), 'revision', CAST(:revision AS integer))))))"
        ),
        {"user_id": user.id, "profile_id": profile_id, "revision": revision},
    ).scalar_one()


def get_profile_revision(
    connection: Connection,
    user: AuthUser,
    profile_id: str,
    revision: int,
) -> dict[str, Any]:
    """Return an immutable stand when usable or referenced by a readable workflow or visible preset."""
    row = connection.execute(
        text(
            'SELECT profile.id, history.revision, history.name, history."values", profile.deleted_at '
            "FROM profile_revisions AS history JOIN profiles AS profile ON profile.id = history.profile_id "
            "WHERE history.profile_id = :profile_id AND history.revision = :revision"
        ),
        {"profile_id": profile_id, "revision": revision},
    ).mappings().one_or_none()
    if row is None:
        raise ProfileNotFound("Profil-Stand nicht gefunden")
    usable = row["deleted_at"] is None and can_use_profile(connection, user, profile_id)
    referenced = _revision_referenced_by_workflow(connection, user, profile_id, revision)
    visible_preset = _revision_referenced_by_visible_preset(connection, user, profile_id, revision)
    if not (usable or referenced or visible_preset):
        raise ProfileNotFound("Profil-Stand nicht gefunden")
    return {
        "profile_id": row["id"],
        "revision": row["revision"],
        "name": row["name"],
        "values": row["values"],
    }


def profile_refs(connection: Connection, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Return names, kinds, module types, revisions, and deletion state for existing IDs."""
    profile_ids = list(dict.fromkeys(ids))
    if not profile_ids:
        return {}
    query = text(
        "SELECT id, name, kind, module_type_id, revision, deleted_at FROM profiles WHERE id IN :profile_ids"
    ).bindparams(bindparam("profile_ids", expanding=True))
    rows = connection.execute(query, {"profile_ids": profile_ids}).mappings()
    return {
        row["id"]: {
            "name": row["name"],
            "kind": row["kind"],
            "module_type_id": row["module_type_id"],
            "current_revision": row["revision"],
            "deleted": row["deleted_at"] is not None,
        }
        for row in rows
    }


def profile_lookup(connection: Connection) -> Callable[[str], dict[str, Any] | None]:
    """Return a profile validator lookup that queries each identifier at most once."""
    cache: dict[str, dict[str, Any] | None] = {}

    def lookup(profile_id: str) -> dict[str, Any] | None:
        if profile_id not in cache:
            row = connection.execute(
                text(
                    "SELECT profile.kind, profile.name, "
                    "array_agg(history.revision ORDER BY history.revision) AS revisions "
                    "FROM profiles AS profile LEFT JOIN profile_revisions AS history ON history.profile_id = profile.id "
                    "WHERE profile.id = :profile_id GROUP BY profile.id"
                ),
                {"profile_id": profile_id},
            ).mappings().one_or_none()
            cache[profile_id] = None if row is None else {
                "kind": row["kind"], "name": row["name"], "revisions": set(row["revisions"] or []),
            }
        return cache[profile_id]

    return lookup


def resolve_job_profiles(connection: Connection, refs: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Load immutable profile data for job references, including deleted profiles."""
    requested = list(dict.fromkeys((ref["id"], ref["revision"]) for ref in refs))
    if not requested:
        return {}
    profile_ids = list(dict.fromkeys(profile_id for profile_id, _ in requested))
    revisions = list(dict.fromkeys(revision for _, revision in requested))
    revisions_by_profile: dict[str, set[int]] = {}
    for profile_id, revision in requested:
        revisions_by_profile.setdefault(profile_id, set()).add(revision)
    rows = connection.execute(
        text(
            'SELECT profile_id, revision, name, "values" FROM profile_revisions '
            "WHERE profile_id IN :profile_ids AND revision IN :revisions"
        ).bindparams(
            bindparam("profile_ids", expanding=True), bindparam("revisions", expanding=True),
        ),
        {"profile_ids": profile_ids, "revisions": revisions},
    ).mappings()
    histories = {(row["profile_id"], row["revision"]): dict(row) for row in rows}
    for profile_id in profile_ids:
        if len(revisions_by_profile[profile_id]) < 2:
            continue
        name = connection.execute(
            text("SELECT name FROM profiles WHERE id = :profile_id"),
            {"profile_id": profile_id},
        ).scalar_one_or_none()
        if name is None:
            existing = next(
                (histories.get((profile_id, revision)) for revision in revisions_by_profile[profile_id]),
                None,
            )
            if existing is None:
                raise ProfileNotFound(f"Profil fehlt: {profile_id}")
            name = existing["name"]
        raise ValueError(f"Profil {name}: mehrere Stände im Modul")
    result: dict[str, dict[str, Any]] = {}
    for profile_id, revision in requested:
        row = histories.get((profile_id, revision))
        if row is None:
            raise ProfileNotFound(f"Profil fehlt: {profile_id}")
        result[profile_id] = {"name": row["name"], "revision": revision, "values": row["values"]}
    return result


def can_use_profile(connection: Connection, user: AuthUser, profile_id: str) -> bool:
    """Return whether the user can use an active profile."""
    row = connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM profiles AS profile WHERE profile.id = :profile_id "
            "AND profile.deleted_at IS NULL AND (:is_admin OR profile.owner_user_id = :user_id OR EXISTS ("
            "SELECT 1 FROM object_shares AS share WHERE share.object_type = 'profile' "
            "AND share.object_id = profile.id AND share.access IN ('use', 'reshare') "
            "AND (share.user_id = :user_id OR share.user_id IS NULL))))"
        ),
        {"profile_id": profile_id, "is_admin": user.is_admin, "user_id": user.id},
    ).scalar_one()
    return bool(row)
