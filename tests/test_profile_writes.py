"""Tests for profile reads, validation, revisions, and ownership."""

# IMPORTS
import json

import pytest
from sqlalchemy import text

from auth_helpers import create_test_user
from marathon.modules import profile_kinds, transcode
from marathon.server.db.profile_writes import (
    ProfileForbidden,
    ProfileNotFound,
    ProfileValidationError,
    create_profile,
    delete_profile,
    get_profile_revision,
    resolve_job_profiles,
    update_profile,
)


# FUNC
def _insert_module_type(connection, module_type_id, name, category):
    """Add a catalog module row needed by profile persistence."""
    connection.execute(text(
        "INSERT INTO module_types (id, name, category, icon, has_input) "
        "VALUES (:id, :name, :category, 'test', false)"
    ), {"id": module_type_id, "name": name, "category": category})


def _profile_values(type_id, kind):
    """Build profile values from declared defaults for a module kind."""
    values = {}
    for field in profile_kinds(type_id)[kind]["fields"]:
        if "default" not in field:
            continue
        current = values
        parts = field["key"].split(".")
        for part in parts[:-1]:
            current = current.setdefault(part, {})
        current[parts[-1]] = field["default"]
    if type_id == "analyse":
        values["tool"] = kind
    return values


def test_profile_write_permissions_names_and_revisions(db_engine):
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "profile-owner@test.local")
        stranger = create_test_user(connection, "profile-stranger@test.local")
        _insert_module_type(connection, "transcode", "Transcode", "media")
        _insert_module_type(connection, "analyse", "Analyse", "media")

        profile = create_profile(
            connection, owner, module_type_id="transcode", kind="transcode",
            name="  Proxy  ", values=_profile_values("transcode", "transcode"),
        )
        assert profile["name"] == "Proxy"
        assert profile["revision"] == 1

        with pytest.raises(ProfileForbidden, match="Nur für Besitzer oder Admins"):
            update_profile(connection, stranger, profile["id"], name="Nope", values=profile["values"])

        with pytest.raises(ProfileValidationError, match="Name bereits vergeben: proxy"):
            create_profile(
                connection, stranger, module_type_id="transcode", kind="transcode",
                name="proxy", values=_profile_values("transcode", "transcode"),
            )

        other_kind = create_profile(
            connection, owner, module_type_id="analyse", kind="digital_silence",
            name="Proxy", values=_profile_values("analyse", "digital_silence"),
        )
        assert other_kind["name"] == "Proxy"

        changed = dict(profile["values"])
        changed["video"] = {**changed["video"], "bitrate": "5M"}
        updated = update_profile(connection, owner, profile["id"], name="Proxy 2", values=changed)
        assert updated["revision"] == 2
        unchanged = update_profile(connection, owner, profile["id"], name="Proxy 2", values=changed)
        assert unchanged["revision"] == 2

        delete_profile(connection, owner, profile["id"])
        resolved = resolve_job_profiles(connection, [{"id": profile["id"], "revision": 1}])
        assert resolved[profile["id"]] == {
            "name": "Proxy", "revision": 1, "values": profile["values"],
        }



def test_resolve_job_profiles_rejects_multiple_stands(db_engine):
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "profile-multiple-stands@test.local")
        _insert_module_type(connection, "transcode", "Transcode", "media")
        profile = create_profile(
            connection, owner, module_type_id="transcode", kind="transcode",
            name="Proxy", values=_profile_values("transcode", "transcode"),
        )
        update_profile(connection, owner, profile["id"], name="Proxy neu", values=profile["values"])
        with pytest.raises(ValueError, match="Profil Proxy neu: mehrere Stände im Modul"):
            resolve_job_profiles(connection, [
                {"id": profile["id"], "revision": 1},
                {"id": profile["id"], "revision": 2},
            ])



def test_profile_revision_reads_require_use_or_a_visible_reference(db_engine):
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "profile-read-owner@test.local")
        reader = create_test_user(connection, "profile-read-user@test.local")
        outsider = create_test_user(connection, "profile-read-outsider@test.local")
        _insert_module_type(connection, "transcode", "Transcode", "media")
        values = _profile_values("transcode", "transcode")
        profile = create_profile(
            connection, owner, module_type_id="transcode", kind="transcode",
            name="Workflow reference", values=values,
        )
        expected = {
            "profile_id": profile["id"], "revision": 1,
            "name": profile["name"], "values": profile["values"],
        }
        with pytest.raises(ProfileNotFound, match="Profil-Stand nicht gefunden"):
            get_profile_revision(connection, outsider, profile["id"], 1)

        workflow_settings = json.dumps({"profile": {"id": profile["id"], "revision": 1}})
        connection.execute(
            text("INSERT INTO workflows (id, name, owner_user_id) VALUES ('profile-flow', 'Profile flow', :owner_id)"),
            {"owner_id": owner.id},
        )
        connection.execute(text("INSERT INTO workflow_versions (workflow_id, version) VALUES ('profile-flow', 1)"))
        connection.execute(
            text(
                "INSERT INTO workflow_modules (workflow_id, version, id, type_id, name, position_x, position_y, settings) "
                "VALUES ('profile-flow', 1, 'profile-module', 'transcode', 'Transcode', 0, 0, CAST(:settings AS jsonb))"
            ),
            {"settings": workflow_settings},
        )
        connection.execute(
            text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES ('workflow', 'profile-flow', :user_id, 'view')"
            ),
            {"user_id": reader.id},
        )
        assert get_profile_revision(connection, reader, profile["id"], 1) == expected
        delete_profile(connection, owner, profile["id"])
        assert get_profile_revision(connection, reader, profile["id"], 1) == expected
        connection.execute(
            text("DELETE FROM object_shares WHERE object_type = 'workflow' AND object_id = 'profile-flow'")
        )
        with pytest.raises(ProfileNotFound, match="Profil-Stand nicht gefunden"):
            get_profile_revision(connection, reader, profile["id"], 1)

        preset_profile = create_profile(
            connection, owner, module_type_id="transcode", kind="transcode",
            name="Preset reference", values=values,
        )
        preset_settings = json.dumps({"profile": {"id": preset_profile["id"], "revision": 1}})
        connection.execute(
            text(
                "INSERT INTO presets (id, name, owner_user_id, module_type_id, settings) "
                "VALUES ('preset-profile-reference', 'Profile preset', :owner_id, 'transcode', CAST(:settings AS jsonb))"
            ),
            {"owner_id": reader.id, "settings": preset_settings},
        )
        assert get_profile_revision(connection, reader, preset_profile["id"], 1) == {
            "profile_id": preset_profile["id"], "revision": 1,
            "name": preset_profile["name"], "values": preset_profile["values"],
        }


def test_profile_writes_prune_hidden_fields_before_validation_and_storage(db_engine, monkeypatch):
    fields = [
        {"key": "enabled", "label": "Aktiv", "type": "bool"},
        {"key": "video.rate", "label": "Rate", "type": "number", "required": True,
         "visible_if": {"enabled": [True]}},
    ]
    descriptor = {"kind": "transcode", "label": "Transcode", "fields": fields}
    monkeypatch.setattr(transcode, "MODULE", {**transcode.MODULE, "profiles": [descriptor]})
    checked_values = []

    def validate_profile(kind, values):
        checked_values.append(values)
        return {}

    monkeypatch.setattr(transcode, "validate_profile", validate_profile)
    hidden = {"enabled": False, "video": {"rate": "ignored"}}
    visible = {"enabled": True, "video": {"rate": 5}}
    expected = {"enabled": False}
    with db_engine.begin() as connection:
        owner = create_test_user(connection, "profile-visibility@test.local")
        _insert_module_type(connection, "transcode", "Transcode", "media")
        profile = create_profile(
            connection, owner, module_type_id="transcode", kind="transcode", name="Proxy", values=hidden,
        )
        assert profile["values"] == expected
        assert get_profile_revision(connection, owner, profile["id"], 1)["values"] == expected
        with pytest.raises(ProfileValidationError, match="^Rate: Ungültige Zahl$"):
            update_profile(connection, owner, profile["id"], name="Proxy", values={**hidden, "enabled": True})
        visible_profile = update_profile(connection, owner, profile["id"], name="Proxy", values=visible)
        assert visible_profile["values"] == visible
        updated = update_profile(connection, owner, profile["id"], name="Proxy", values=hidden)
        assert updated["values"] == expected
        assert get_profile_revision(connection, owner, profile["id"], 3)["values"] == expected
    assert checked_values == [expected, visible, expected]
