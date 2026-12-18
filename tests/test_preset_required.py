"""Preset API coverage for required settings and validator compatibility."""

# IMPORTS
from collections.abc import Callable, Iterator, Mapping
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from marathon.modules import load_catalog, wait
from marathon.server.api.deps import current_user, get_engine
from marathon.server.api.presets import router
from marathon.server.auth.sessions import AuthUser
from marathon.server.db.catalog_writes import sync_module_types


# CONFIG
preset_url = "/api/v1/presets"
lock_error = "Sperren und Ausblenden nur mit Wert"


# FUNC
@pytest.fixture
def required_preset_api(
    db_engine: Engine, monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TestClient, list[bool]]]:
    """Serve the preset router with required fields on a patched module."""
    with db_engine.begin() as connection:
        sync_module_types(connection, load_catalog())
    monkeypatch.setattr(wait, "MODULE", {**wait.MODULE, "settings": [
        {"key": "other", "label": "Andere Einstellung", "type": "text", "default": ""},
        {"key": "title", "label": "Titel", "type": "text", "default": "", "required": True},
        {"key": "outputs", "label": "Ausgänge", "type": "rows", "default": [], "required": True, "columns": [
            {"key": "profile", "label": "Profil", "type": "profile", "required": True},
            {"key": "note", "label": "Notiz", "type": "text"},
        ]},
    ]})
    allow_empty_calls: list[bool] = []

    def validate_settings(settings: Mapping[str, Any], *, allow_empty: bool = False) -> dict[str, str]:
        allow_empty_calls.append(allow_empty)
        errors = {"other": "Ungültiger Wert"} if settings["other"] == "invalid" else {}
        if not allow_empty and any(not row.get("profile") for row in settings["outputs"]):
            errors["outputs"] = "Profil fehlt"
        return errors

    def validate_profile_refs(
        settings: Mapping[str, Any], lookup: Callable[[str], Mapping[str, Any] | None],
    ) -> dict[str, str]:
        for row in settings["outputs"]:
            profile = row.get("profile")
            if profile and lookup(profile["id"]) is None:
                return {"outputs": "Profil unbekannt"}
        return {}

    monkeypatch.setattr(wait, "validate_settings", validate_settings)
    monkeypatch.setattr(wait, "validate_profile_refs", validate_profile_refs, raising=False)
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.dependency_overrides[current_user] = lambda: AuthUser("test-admin", "", "", "admin", "")
    app.dependency_overrides[get_engine] = lambda: db_engine
    with TestClient(app) as client:
        yield client, allow_empty_calls


def test_empty_required_fields_can_be_saved_unlocked(required_preset_api):
    client, _ = required_preset_api
    settings = {"title": "", "outputs": [{"profile": None}]}
    response = client.post(preset_url, json={"name": "Frei", "module_type_id": "wait", "settings": settings})
    assert response.status_code == 201, response.text
    assert response.json()["settings"] == {"other": "", **settings}


@pytest.mark.parametrize(("key_list", "value"), [("locked_keys", "  "), ("hidden_keys", None)])
def test_empty_required_title_cannot_be_locked_or_hidden(required_preset_api, key_list, value):
    client, _ = required_preset_api
    response = client.post(preset_url, json={
        "name": "Leer", "module_type_id": "wait", "settings": {"title": value}, key_list: ["title"],
    })
    assert (response.status_code, response.json()) == (422, {"detail": f"Titel: {lock_error}"})


@pytest.mark.parametrize("outputs", [[], [{"profile": None}]], ids=["no-rows", "missing-profile"])
def test_incomplete_required_outputs_cannot_be_locked_on_update(required_preset_api, outputs):
    client, _ = required_preset_api
    created = client.post(preset_url, json={"name": "Ausgabe", "module_type_id": "wait"})
    assert created.status_code == 201, created.text
    response = client.put(f"{preset_url}/{created.json()['id']}", json={
        "name": "Ausgabe", "settings": {"outputs": outputs}, "locked_keys": ["outputs"], "hidden_keys": [],
    })
    assert (response.status_code, response.json()) == (422, {"detail": f"Ausgänge: {lock_error}"})


def test_filled_required_title_can_be_locked(required_preset_api):
    client, _ = required_preset_api
    response = client.post(preset_url, json={
        "name": "Fest", "module_type_id": "wait", "settings": {"title": "Wert"}, "locked_keys": ["title"],
    })
    assert response.status_code == 201, response.text
    assert response.json()["locked_keys"] == ["title"]


def test_preset_validator_receives_allow_empty(required_preset_api):
    client, calls = required_preset_api
    response = client.post(preset_url, json={"name": "Aufruf", "module_type_id": "wait"})
    assert response.status_code == 201, response.text
    assert calls == [True]


def test_required_field_error_takes_priority_in_descriptor_order(required_preset_api):
    client, _ = required_preset_api
    response = client.post(preset_url, json={
        "name": "Reihenfolge", "module_type_id": "wait", "settings": {"other": "invalid"},
        "locked_keys": ["outputs", "title"],
    })
    assert (response.status_code, response.json()) == (422, {"detail": f"Titel: {lock_error}"})


def test_unknown_profiles_still_fail_in_unlocked_rows(required_preset_api):
    client, _ = required_preset_api
    response = client.post(preset_url, json={
        "name": "Profilprüfung", "module_type_id": "wait",
        "settings": {"outputs": [{"profile": {"id": "unknown-profile", "revision": 1}}]},
    })
    assert (response.status_code, response.json()) == (422, {"detail": "Ausgänge: Profil unbekannt"})


def test_legacy_validator_keeps_ignoring_empty_values(required_preset_api, monkeypatch):
    client, _ = required_preset_api

    def validate_settings(settings: Mapping[str, Any]) -> dict[str, str]:
        return {"title": "Text erwartet"}

    monkeypatch.setattr(wait, "validate_settings", validate_settings)
    payload = {"name": "Legacy", "module_type_id": "wait"}
    response = client.post(preset_url, json={**payload, "settings": {"title": {}}})
    assert response.status_code == 201, response.text
    response = client.post(preset_url, json={**payload, "name": "Legacy ungültig", "settings": {"title": 42}})
    assert (response.status_code, response.json()) == (422, {"detail": "Titel: Text erwartet"})


@pytest.mark.parametrize("key_list", ["locked_keys", "hidden_keys"])
def test_empty_path_reference_in_required_row_cannot_be_restricted(required_preset_api, monkeypatch, key_list):
    client, _ = required_preset_api
    settings = list(wait.MODULE["settings"])
    outputs = dict(settings[-1])
    outputs["columns"] = [*outputs["columns"], {"key": "target", "label": "Ordner", "type": "path", "required": True}]
    settings[-1] = outputs
    monkeypatch.setattr(wait, "MODULE", {**wait.MODULE, "settings": settings})
    monkeypatch.setattr(wait, "validate_profile_refs", lambda settings, lookup: {})
    response = client.post(preset_url, json={
        "name": "Leerer Ordner", "module_type_id": "wait",
        "settings": {"outputs": [{"profile": {"id": "p", "revision": 1}, "target": {"location": "local", "worker_id": None, "path": "  "}}]},
        key_list: ["outputs"],
    })
    assert (response.status_code, response.json()) == (422, {"detail": f"Ausgänge: {lock_error}"})
