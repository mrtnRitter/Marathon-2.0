"""Rule W: every workflow recipient may use each preset and profile the workflow references."""

# IMPORTS
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.engine import Connection

from marathon.modules import profile_refs


# CONFIG
app_name = "marathon-workflow-reach"
app_version = "1.0"
_entry_tables = (("preset", "presets", "Preset"), ("profile", "profiles", "Profil"))


class WorkflowReachError(ValueError):
    """A recipient may not use a preset or profile referenced by the workflow."""


# FUNC
def workflow_entry_ids(modules: Iterable[Mapping[str, Any]]) -> dict[str, set[str]]:
    """Return referenced preset and profile IDs of workflow modules."""
    ids: dict[str, set[str]] = {"preset": set(), "profile": set()}
    for module in modules:
        settings = module.get("settings")
        if not isinstance(settings, Mapping):
            continue
        reference = settings.get("_preset")
        if isinstance(reference, Mapping) and isinstance(reference.get("id"), str):
            ids["preset"].add(reference["id"])
        ids["profile"].update(ref["id"] for ref in profile_refs(module["type_id"], settings) if isinstance(ref.get("id"), str))
    return ids


def current_modules(connection: Connection, workflow_id: str) -> list[dict[str, Any]]:
    """Load the modules of a workflow's current graph version."""
    rows = connection.execute(
        text(
            "SELECT module.type_id, module.settings FROM workflow_modules AS module "
            "JOIN workflows AS workflow ON workflow.id = module.workflow_id "
            "AND workflow.current_version = module.version WHERE workflow.id = :workflow_id"
        ),
        {"workflow_id": workflow_id},
    ).mappings()
    return [dict(row) for row in rows]


def workflow_recipients(connection: Connection, workflow_id: str) -> list[str | None]:
    """Return the user owner and every share recipient; None stands for "Alle"."""
    owner = connection.execute(
        text("SELECT owner_user_id FROM workflows WHERE id = :workflow_id"), {"workflow_id": workflow_id},
    ).scalar_one_or_none()
    shares = connection.execute(
        text("SELECT user_id FROM object_shares WHERE object_type = 'workflow' AND object_id = :workflow_id"),
        {"workflow_id": workflow_id},
    ).scalars()
    return [*([owner] if owner is not None else []), *shares]


def unusable_entries(
    connection: Connection, recipients: Sequence[str | None], entry_ids: Mapping[str, Iterable[str]],
) -> list[str]:
    """Label active presets and profiles that at least one recipient may not use."""
    labels: list[str] = []
    if not recipients:
        return labels
    for object_type, table, label in _entry_tables:
        ids = sorted(set(entry_ids.get(object_type, ())))
        if not ids:
            continue
        names = connection.execute(
            text(
                f"SELECT DISTINCT entry.name FROM {table} AS entry "
                "CROSS JOIN unnest(CAST(:recipients AS text[])) AS recipient(user_id) "
                "LEFT JOIN users AS account ON account.id = recipient.user_id "
                "WHERE entry.id IN :ids AND entry.deleted_at IS NULL "
                "AND account.role IS DISTINCT FROM 'admin' "
                "AND (recipient.user_id IS NULL OR entry.owner_user_id IS DISTINCT FROM recipient.user_id) "
                "AND NOT EXISTS (SELECT 1 FROM object_shares AS share "
                "WHERE share.object_type = :object_type AND share.object_id = entry.id "
                "AND (share.user_id IS NULL OR share.user_id = recipient.user_id)) "
                "ORDER BY entry.name"
            ).bindparams(bindparam("ids", expanding=True)),
            {"recipients": list(recipients), "ids": ids, "object_type": object_type},
        ).scalars()
        labels.extend(f"{label} „{name}“" for name in names)
    return labels


def require_usable_entries(
    connection: Connection, recipients: Sequence[str | None], entry_ids: Mapping[str, Iterable[str]],
) -> None:
    """Reject recipients who may not use every referenced preset and profile."""
    labels = unusable_entries(connection, recipients, entry_ids)
    if labels:
        raise WorkflowReachError(f"Nicht für alle Empfänger freigegeben: {', '.join(labels)}")


def revoke_unreachable_workflow_shares(
    connection: Connection, entries: Mapping[str, Iterable[str]],
) -> list[dict[str, Any]]:
    """Remove workflow shares whose recipients lost access to referenced entries."""
    affected = {kind: set(entries.get(kind, ())) for kind in ("preset", "profile")}
    if not any(affected.values()):
        return []

    workflows = connection.execute(
        text(
            "SELECT DISTINCT workflow.id, workflow.name FROM workflows AS workflow "
            "JOIN object_shares AS share ON share.object_type = 'workflow' "
            "AND share.object_id = workflow.id WHERE workflow.deleted_at IS NULL "
            "ORDER BY workflow.name, workflow.id"
        )
    ).mappings()
    removed: list[dict[str, Any]] = []
    for workflow in workflows:
        entry_ids = workflow_entry_ids(current_modules(connection, workflow["id"]))
        if not any(affected[kind] & entry_ids[kind] for kind in affected):
            continue

        shares = connection.execute(
            text(
                "SELECT share.user_id, recipient.display_name, recipient.email "
                "FROM object_shares AS share LEFT JOIN users AS recipient ON recipient.id = share.user_id "
                "WHERE share.object_type = 'workflow' AND share.object_id = :workflow_id"
            ),
            {"workflow_id": workflow["id"]},
        ).mappings()
        for share in shares:
            recipient_id = share["user_id"]
            if not unusable_entries(connection, [recipient_id], entry_ids):
                continue
            connection.execute(
                text(
                    "DELETE FROM object_shares WHERE object_type = 'workflow' "
                    "AND object_id = :workflow_id AND user_id IS NOT DISTINCT FROM :user_id"
                ),
                {"workflow_id": workflow["id"], "user_id": recipient_id},
            )
            removed.append({
                "workflow_id": workflow["id"],
                "workflow_name": workflow["name"],
                "user_id": recipient_id,
                "display_name": "Alle" if recipient_id is None else str(
                    share["display_name"] or share["email"] or ""
                ),
            })

    removed.sort(key=lambda item: (
        item["workflow_name"].casefold(),
        0 if item["user_id"] is None else 1,
        item["display_name"].casefold(),
        item["workflow_id"],
    ))
    return removed
