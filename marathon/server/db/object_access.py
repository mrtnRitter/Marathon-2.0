"""Unified access checks and sharing helpers for supported objects."""

# IMPORTS
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

from fastapi import HTTPException
from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from marathon.server.auth.sessions import AuthUser


# CONFIG
app_name = "marathon-object-access"
app_version = "1.0"
object_types = ("workflow",)
reshare_object_types = ("preset", "profile")
share_object_types = (*object_types, *reshare_object_types)
access_levels = ("view", "use", "reshare", "edit", "owner")
share_levels = ("view", "use", "edit")
reshare_share_levels = ("use", "reshare")
_object_tables = {"workflow": "workflows", "preset": "presets", "profile": "profiles"}
_access_ranks = {"view": 1, "use": 2, "reshare": 2, "edit": 3, "owner": 4}
_access_error_messages = {
    "workflow": ("Workflow nicht gefunden", "Keine Berechtigung für diesen Workflow"),
    "preset": ("Preset nicht gefunden", "Keine Berechtigung für dieses Preset"),
    "profile": ("Profil nicht gefunden", "Keine Berechtigung für dieses Profil"),
}


class ShareValidationError(ValueError):
    """A share or owner value violates the access-management contract."""


@dataclass(frozen=True)
class SharePolicy:
    """The current owner's sharing policy and the caller's privileges."""

    owner_id: str | None
    can_manage: bool
    share_blocked: bool


# FUNC
def _object_table(object_type: str) -> str:
    """Return the table for a supported object type."""
    try:
        return _object_tables[object_type]
    except KeyError as error:
        raise ValueError(f"Unbekannter Objekttyp: {object_type}") from error


def _validate_minimum(minimum: str) -> int:
    """Return a minimum access rank or reject an unknown level."""
    try:
        return _access_ranks[minimum]
    except KeyError as error:
        raise ValueError(f"Unbekannte Mindeststufe: {minimum}") from error


def access_level_sql(user: AuthUser | None, object_type: str, alias: str) -> tuple[str, dict[str, Any]]:
    """Return a row expression for the effective access level or NULL."""
    _object_table(object_type)
    if user is None or user.is_admin:
        return "'owner'", {}
    user_parameter = f"{alias}_access_user_id"
    type_parameter = f"{alias}_access_object_type"
    return (
        f"CASE WHEN {alias}.owner_user_id = :{user_parameter} THEN 'owner' ELSE ("
        "SELECT share.access FROM object_shares AS share "
        f"WHERE share.object_type = :{type_parameter} AND share.object_id = {alias}.id "
        f"AND (share.user_id = :{user_parameter} OR share.user_id IS NULL) "
        "ORDER BY CASE share.access WHEN 'view' THEN 1 WHEN 'use' THEN 2 WHEN 'reshare' THEN 3 "
        "WHEN 'edit' THEN 4 ELSE 0 END DESC "
        "LIMIT 1) END",
        {user_parameter: user.id, type_parameter: object_type},
    )


def object_access_map(
    connection: Connection,
    user: AuthUser | None,
    object_type: str,
    object_ids: Iterable[str],
) -> dict[str, str | None]:
    """Resolve access for many IDs with a single database query."""
    table = _object_table(object_type)
    ids = list(dict.fromkeys(object_ids))
    if not ids:
        return {}
    level_sql, parameters = access_level_sql(user, object_type, "target")
    deleted_filter = " AND target.deleted_at IS NULL" if object_type in {"workflow", "preset", "profile"} else ""
    query = text(
        f"SELECT target.id, {level_sql} AS access FROM {table} AS target "
        f"WHERE target.id IN :object_access_ids{deleted_filter}"
    ).bindparams(bindparam("object_access_ids", expanding=True))
    rows = connection.execute(query, {**parameters, "object_access_ids": ids}).mappings()
    result: dict[str, str | None] = {object_id: None for object_id in ids}
    result.update({row["id"]: row["access"] for row in rows})
    return result


def object_access(connection: Connection, user: AuthUser | None, object_type: str, object_id: str) -> str | None:
    """Return an object's effective access level, or None if it is hidden."""
    return object_access_map(connection, user, object_type, [object_id])[object_id]


def share_level(connection: Connection, user: AuthUser, object_type: str, object_id: str) -> str | None:
    """Return a user's effective use or reshare grant, excluding owners and admins."""
    if user.is_admin:
        return None
    table = _object_table(object_type)
    row = connection.execute(
        text(f"""
            SELECT object.owner_user_id,
                   (SELECT share.access FROM object_shares AS share
                    WHERE share.object_type = :object_type AND share.object_id = object.id
                      AND (share.user_id = :user_id OR share.user_id IS NULL)
                    ORDER BY CASE share.access WHEN 'use' THEN 1 WHEN 'reshare' THEN 2 ELSE 0 END DESC
                    LIMIT 1) AS access
            FROM {table} AS object
            WHERE object.id = :object_id AND object.deleted_at IS NULL
        """),
        {"object_type": object_type, "object_id": object_id, "user_id": user.id},
    ).mappings().one_or_none()
    if row is None or row["owner_user_id"] == user.id:
        return None
    return row["access"] if row["access"] in reshare_share_levels else None


def require_access(
    connection: Connection,
    user: AuthUser | None,
    object_type: str,
    object_id: str,
    minimum: str,
) -> str:
    """Require an access level while hiding objects without any access."""
    _object_table(object_type)
    minimum_rank = _validate_minimum(minimum)
    access = object_access(connection, user, object_type, object_id)
    not_found, forbidden = _access_error_messages[object_type]
    if access is None:
        raise HTTPException(status_code=404, detail=not_found)
    if _access_ranks[access] < minimum_rank:
        raise HTTPException(status_code=403, detail=forbidden)
    return access


def access_filter_sql(
    user: AuthUser | None,
    object_type: str,
    alias: str,
    minimum: str = "view",
) -> tuple[str, dict[str, Any]]:
    """Return a SQL predicate for rows meeting the minimum access level."""
    _object_table(object_type)
    minimum_rank = _validate_minimum(minimum)
    deleted_filter = f"{alias}.deleted_at IS NULL" if object_type in {"workflow", "preset", "profile"} else "TRUE"
    if user is None or user.is_admin:
        return deleted_filter, {}
    level_sql, parameters = access_level_sql(user, object_type, alias)
    predicate = (
        f"(CASE ({level_sql}) WHEN 'view' THEN 1 WHEN 'use' THEN 2 WHEN 'reshare' THEN 2 "
        f"WHEN 'edit' THEN 3 WHEN 'owner' THEN 4 ELSE 0 END >= {minimum_rank})"
    )
    return f"({predicate}) AND {deleted_filter}", parameters


def owner_record(connection: Connection, object_type: str, object_id: str) -> dict[str, str] | None:
    """Return the user owner details, or None for ownerless or missing objects."""
    table = _object_table(object_type)
    row = connection.execute(
        text(
            f"SELECT owner.id, owner.email, owner.display_name FROM {table} AS object "
            "JOIN users AS owner ON owner.id = object.owner_user_id WHERE object.id = :object_id"
        ),
        {"object_id": object_id},
    ).mappings().one_or_none()
    return dict(row) if row is not None else None


def owner_display(owner: Mapping[str, Any] | None) -> str:
    """Format a user's owner label, using Server for ownerless objects."""
    if owner is None:
        return "Server"
    return str(owner.get("display_name") or owner.get("email") or "")


def actor_name(user: AuthUser) -> str:
    """Return the display name used in the object event history."""
    if user.id == "emergency":
        return "Server"
    return user.display_name or user.email


def prepare_resharing(
    connection: Connection, user: AuthUser, object_type: str, object_id: str, *, writing: bool = False,
    lock_timeout: str | None = "5s",
) -> SharePolicy:
    """Check visibility and sharing privileges, locking the object first for writes."""
    table = _object_table(object_type)
    blocked_sql = "share_blocked" if object_type == "preset" else "FALSE AS share_blocked"
    lock_sql = " FOR UPDATE" if writing else ""
    if writing and lock_timeout is not None:
        if lock_timeout == "5s":
            connection.execute(text("SET LOCAL lock_timeout = '5s'"))
        else:
            connection.execute(
                text("SELECT set_config('lock_timeout', :lock_timeout, true)"),
                {"lock_timeout": lock_timeout},
            )
    row = connection.execute(
        text(f"SELECT owner_user_id, {blocked_sql} FROM {table} "
             f"WHERE id = :object_id AND deleted_at IS NULL{lock_sql}"),
        {"object_id": object_id},
    ).mappings().one_or_none()
    not_found, _ = _access_error_messages[object_type]
    if row is None:
        raise HTTPException(status_code=404, detail=not_found)

    is_owner = row["owner_user_id"] == user.id
    can_manage = user.is_admin or is_owner
    if not can_manage:
        require_access(connection, user, object_type, object_id, "view")
        if share_level(connection, user, object_type, object_id) != "reshare":
            raise HTTPException(status_code=403, detail=_access_error_messages[object_type][1])
    if writing and row["share_blocked"] and is_owner and not user.is_admin:
        raise HTTPException(status_code=403, detail="Dieses Preset darf nicht geteilt werden")
    return SharePolicy(row["owner_user_id"], can_manage, row["share_blocked"])


def deny_resharing(object_type: str) -> None:
    """Reject a request to change the sharing policy without management privileges."""
    raise HTTPException(status_code=403, detail=_access_error_messages[object_type][1])


def list_shares(
    connection: Connection, object_type: str, object_id: str, *, granted_by: str | None = None,
) -> list[dict[str, Any]]:
    """List global access first, then user shares by email, optionally scoped to one grantor."""
    _object_table(object_type)
    reshare = object_type in reshare_object_types
    grantor_fields = ", grantor.id AS grantor_id, grantor.email AS grantor_email, grantor.display_name AS grantor_name"
    grantor_join = "LEFT JOIN users AS grantor ON grantor.id = share.granted_by "
    grantor_filter = "AND share.granted_by = :granted_by " if reshare and granted_by is not None else ""
    rows = connection.execute(
        text(
            "SELECT share.user_id, shared_user.email, shared_user.display_name, share.access"
            f"{grantor_fields if reshare else ''} "
            "FROM object_shares AS share LEFT JOIN users AS shared_user ON shared_user.id = share.user_id "
            f"{grantor_join if reshare else ''}"
            "WHERE share.object_type = :object_type AND share.object_id = :object_id "
            f"{grantor_filter}"
            "ORDER BY CASE WHEN share.user_id IS NULL THEN 0 ELSE 1 END, shared_user.email, share.user_id"
        ),
        {"object_type": object_type, "object_id": object_id, "granted_by": granted_by},
    ).mappings()
    shares = []
    for row in rows:
        share = dict(row)
        if share["user_id"] is None:
            share.update(email="", display_name="Alle")
        if reshare:
            grantor = {key: share.pop(column) for key, column in (
                ("id", "grantor_id"), ("email", "grantor_email"), ("display_name", "grantor_name"),
            )}
            share["granted_by"] = grantor if grantor["id"] is not None else None
        shares.append(share)
    return shares


def _owner_user_id(connection: Connection, object_type: str, object_id: str) -> str | None:
    """Return the user owner ID for a supported object."""
    table = _object_table(object_type)
    return connection.execute(
        text(f"SELECT owner_user_id FROM {table} WHERE id = :object_id"),
        {"object_id": object_id},
    ).scalar_one_or_none()


def _user_exists(connection: Connection, user_id: str) -> bool:
    """Return whether a share recipient or owner account exists."""
    return connection.execute(
        text("SELECT 1 FROM users WHERE id = :user_id"), {"user_id": user_id}
    ).scalar_one_or_none() is not None


def _validate_shares(
    connection: Connection, object_type: str, owner_id: str | None,
    shares: Sequence[Mapping[str, Any]], *, delegated: bool = False,
) -> list[str | None]:
    user_ids = [share.get("user_id") for share in shares]
    if delegated and None in user_ids:
        raise ShareValidationError("Weitergabe nur an einzelne Nutzer")
    seen: set[str | None] = set()
    for user_id in user_ids:
        if user_id in seen:
            if user_id is None:
                raise ShareValidationError("„Alle“ doppelt")
            raise ShareValidationError(f"Nutzer doppelt: {user_id}")
        seen.add(user_id)

    allowed_levels = reshare_share_levels if object_type in reshare_object_types else share_levels
    for share in shares:
        access = share.get("access")
        if access not in allowed_levels:
            raise ShareValidationError(f"Ungültige Freigabestufe: {access}")

    if any(user_id is not None and user_id == owner_id for user_id in user_ids):
        raise ShareValidationError("Der Besitzer kann nicht freigegeben werden")

    for user_id in user_ids:
        if user_id is not None and (user_id == "emergency" or not _user_exists(connection, user_id)):
            raise ShareValidationError(f"Unbekannter Nutzer: {user_id}")

    return user_ids


def replace_shares(
    connection: Connection,
    object_type: str,
    object_id: str,
    shares: Sequence[Mapping[str, Any]],
) -> None:
    """Validate and replace all workflow shares."""
    _validate_shares(connection, object_type, _owner_user_id(connection, object_type, object_id), shares)
    validated = [
        {"user_id": share.get("user_id"), "access": share.get("access")}
        for share in shares
    ]

    connection.execute(
        text("DELETE FROM object_shares WHERE object_type = :object_type AND object_id = :object_id"),
        {"object_type": object_type, "object_id": object_id},
    )
    if validated:
        connection.execute(
            text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access, updated_at) "
                "VALUES (:object_type, :object_id, :user_id, :access, now())"
            ),
            [{"object_type": object_type, "object_id": object_id, **share} for share in validated],
        )


def lock_user_resharing_objects(connection: Connection, user_id: str) -> list[tuple[str, str]]:
    """Lock affected presets and profiles before the locked user's grants are deleted."""
    objects = []
    for object_type in reshare_object_types:
        table = _object_table(object_type)
        object_ids = connection.execute(
            text(f"""
                SELECT target.id FROM {table} AS target
                JOIN (SELECT DISTINCT object_id FROM object_shares
                      WHERE object_type = :object_type AND (user_id = :user_id OR granted_by = :user_id)) AS affected
                  ON affected.object_id = target.id
                ORDER BY target.id FOR UPDATE OF target
            """),
            {"object_type": object_type, "user_id": user_id},
        ).scalars()
        objects.extend((object_type, object_id) for object_id in object_ids)
    return objects


def prune_reshares(connection: Connection, object_type: str, object_id: str) -> None:
    """Delete delegations unreachable from direct reshare grants or the owner."""
    table = _object_table(object_type)
    connection.execute(
        text(f"""
            WITH RECURSIVE
            target AS (SELECT owner_user_id FROM {table} WHERE id = :object_id),
            shares AS (SELECT user_id, granted_by, access FROM object_shares
                       WHERE object_type = :object_type AND object_id = :object_id),
            valid_resharers(user_id) AS (
                SELECT share.user_id FROM shares AS share CROSS JOIN target
                WHERE share.access = 'reshare' AND share.user_id IS NOT NULL
                  AND (share.granted_by IS NULL OR share.granted_by = target.owner_user_id)
                UNION
                SELECT account.id FROM users AS account
                WHERE EXISTS (
                    SELECT 1 FROM shares AS global_share CROSS JOIN target
                    WHERE global_share.user_id IS NULL AND global_share.access = 'reshare'
                      AND (global_share.granted_by IS NULL OR global_share.granted_by = target.owner_user_id)
                )
                UNION
                SELECT share.user_id FROM shares AS share
                JOIN valid_resharers AS parent ON parent.user_id = share.granted_by
                WHERE share.user_id IS NOT NULL AND share.access = 'reshare'
            )
            DELETE FROM object_shares AS share USING target
            WHERE share.object_type = :object_type AND share.object_id = :object_id
              AND share.granted_by IS NOT NULL AND share.granted_by IS DISTINCT FROM target.owner_user_id
              AND NOT EXISTS (
                  SELECT 1 FROM valid_resharers WHERE valid_resharers.user_id = share.granted_by
              )
              AND NOT EXISTS (
                  SELECT 1 FROM shares AS global_share
                  WHERE global_share.user_id IS NULL AND global_share.access = 'reshare'
                    AND (global_share.granted_by IS NULL OR global_share.granted_by = target.owner_user_id)
              )
        """),
        {"object_type": object_type, "object_id": object_id},
    )


def replace_resharing(
    connection: Connection, object_type: str, object_id: str, shares: Sequence[Mapping[str, Any]],
    policy: SharePolicy, grantor: str | None,
) -> None:
    """Replace the caller's scoped grants, then remove invalid delegations in the locked transaction."""
    _validate_shares(connection, object_type, policy.owner_id, shares, delegated=grantor is not None)
    validated = [
        {"user_id": share.get("user_id"), "access": share.get("access")}
        for share in shares
    ]
    user_ids = [share["user_id"] for share in validated]
    parameters = {"object_type": object_type, "object_id": object_id, "grantor": grantor, "user_ids": user_ids}
    grantor_filter = "AND share.granted_by = :grantor " if grantor is not None else ""
    connection.execute(
        text(
            "DELETE FROM object_shares AS share WHERE share.object_type = :object_type AND share.object_id = :object_id "
            f"{grantor_filter}AND NOT EXISTS (SELECT 1 FROM unnest(CAST(:user_ids AS text[])) AS keep(user_id) "
            "WHERE keep.user_id IS NOT DISTINCT FROM share.user_id)"
        ),
        parameters,
    )
    if validated:
        conflict_action = (
            "DO UPDATE SET access = EXCLUDED.access, updated_at = now() "
            "WHERE object_shares.access IS DISTINCT FROM EXCLUDED.access"
            if grantor is None else
            "DO UPDATE SET access = EXCLUDED.access, updated_at = now() "
            "WHERE object_shares.granted_by = EXCLUDED.granted_by "
            "AND object_shares.access IS DISTINCT FROM EXCLUDED.access"
        )
        connection.execute(
            text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access, granted_by) "
                "VALUES (:object_type, :object_id, :user_id, :access, :grantor) "
                "ON CONFLICT (object_type, object_id, (COALESCE(user_id, ''::text))) "
                f"{conflict_action}"
            ),
            [{"object_type": object_type, "object_id": object_id, "grantor": grantor, **share} for share in validated],
        )
    prune_reshares(connection, object_type, object_id)


def apply_resharing_changes(
    connection: Connection,
    object_type: str,
    object_id: str,
    shares_to_set: Sequence[Mapping[str, Any]],
    user_ids_to_remove: Sequence[str | None],
    policy: SharePolicy,
    grantor: str | None,
) -> None:
    """Apply targeted changes while preserving grants outside the caller's scope."""
    current = {
        share["user_id"]: share["access"]
        for share in list_shares(connection, object_type, object_id, granted_by=grantor)
    }
    for user_id in user_ids_to_remove:
        current.pop(user_id, None)
    for share in shares_to_set:
        current[share.get("user_id")] = share.get("access")
    replace_resharing(
        connection,
        object_type,
        object_id,
        [{"user_id": user_id, "access": access} for user_id, access in current.items()],
        policy,
        grantor,
    )


def set_owner(connection: Connection, object_type: str, object_id: str, user_id: str | None) -> None:
    """Set a user owner after validation and remove their redundant share."""
    table = _object_table(object_type)
    if user_id is not None and (user_id == "emergency" or not _user_exists(connection, user_id)):
        raise ShareValidationError(f"Unbekannter Nutzer: {user_id}")
    if user_id is not None:
        connection.execute(
            text(
                "DELETE FROM object_shares WHERE object_type = :object_type "
                "AND object_id = :object_id AND user_id = :user_id"
            ),
            {"object_type": object_type, "object_id": object_id, "user_id": user_id},
        )
    connection.execute(
        text(f"UPDATE {table} SET owner_user_id = :user_id, updated_at = now() WHERE id = :object_id"),
        {"user_id": user_id, "object_id": object_id},
    )


def delete_object_access(connection: Connection, object_type: str, object_id: str) -> None:
    """Remove shares and editing locks for an object."""
    _object_table(object_type)
    parameters = {"object_type": object_type, "object_id": object_id}
    connection.execute(
        text("DELETE FROM object_shares WHERE object_type = :object_type AND object_id = :object_id"), parameters
    )
    connection.execute(
        text("DELETE FROM edit_locks WHERE object_type = :object_type AND object_id = :object_id"), parameters
    )


def log_event(connection: Connection, actor: AuthUser, object_type: str, object_id: str, text_value: str) -> None:
    """Append an event to an object's history."""
    _object_table(object_type)
    connection.execute(
        text(
            "INSERT INTO object_events (object_type, object_id, actor_user_id, actor_name, text) "
            "VALUES (:object_type, :object_id, :actor_user_id, :actor_name, :text)"
        ),
        {
            "object_type": object_type,
            "object_id": object_id,
            "actor_user_id": actor.id,
            "actor_name": actor_name(actor),
            "text": text_value,
        },
    )


def log_intervention(connection: Connection, actor: AuthUser, object_type: str, object_id: str, text_value: str) -> bool:
    """Log an admin intervention only when another user owns the object."""
    _object_table(object_type)
    owner_id = _owner_user_id(connection, object_type, object_id)
    if not actor.is_admin or owner_id is None or owner_id == actor.id:
        return False
    log_event(connection, actor, object_type, object_id, text_value)
    return True


def list_events(
    connection: Connection,
    object_type: str,
    object_id: str,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """List newest events first, capped at 200 entries."""
    _object_table(object_type)
    bounded_limit = max(0, min(limit, 200))
    rows = connection.execute(
        text(
            "SELECT ts, actor_name AS actor, text FROM object_events "
            "WHERE object_type = :object_type AND object_id = :object_id "
            "ORDER BY ts DESC, id DESC LIMIT :limit"
        ),
        {"object_type": object_type, "object_id": object_id, "limit": bounded_limit},
    ).mappings()
    return [dict(row) for row in rows]
