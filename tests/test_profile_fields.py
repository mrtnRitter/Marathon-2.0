"""Tests for the shared profile form field contract."""

# IMPORTS
from types import SimpleNamespace

import pytest

from marathon.modules import CatalogError, build_catalog, required_keys
from marathon.modules._profile_fields import field_errors, get_value, prune_values, visible_fields


# FUNC
def test_get_value_distinguishes_missing_from_null():
    values = {"video": {"rate": None, "enabled": False}}
    assert get_value(values, "video.rate") == (True, None)
    assert get_value(values, "video.enabled") == (True, False)
    assert get_value(values, "video.codec") == (False, None)
    assert get_value(values, "video.enabled.child") == (False, None)


def test_visibility_requires_both_conditions_and_visible_dependencies():
    rate = {"key": "video.rate", "visible_if": {"video.enabled": [True], "codec": ["h264"]}}
    enabled = {"key": "video.enabled", "default": True, "visible_if": {"mode": ["video"]}}
    codec = {"key": "codec", "default": "h264"}
    mode = {"key": "mode", "default": "video"}
    fields = [rate, enabled, codec, mode]
    assert visible_fields(fields, {}) == fields
    assert visible_fields(fields, {"codec": "aac"}) == [enabled, codec, mode]
    assert visible_fields(fields, {"video": {"enabled": False}}) == [enabled, codec, mode]
    assert visible_fields(fields, {"mode": "audio", "video": {"enabled": True}}) == [codec, mode]


def test_prune_removes_only_hidden_fields_info_and_emptied_parents():
    fields = [
        {"key": "enabled", "type": "bool"},
        {"key": "video.encoder.rate", "type": "number", "visible_if": {"enabled": [True]}},
        {"key": "audio.hint", "type": "info"},
        {"key": "audio.codec", "type": "select"},
    ]
    values = {
        "enabled": False, "video": {"encoder": {"rate": 10}},
        "audio": {"codec": "aac", "hint": "Info", "extra": {}}, "tool": "analyse",
    }
    assert prune_values(fields, values) == {
        "enabled": False, "audio": {"codec": "aac", "extra": {}}, "tool": "analyse",
    }
    assert values["video"] == {"encoder": {"rate": 10}}
    assert values["audio"]["hint"] == "Info"


def test_prune_drops_empty_optional():
    fields = [
        {"key": "video.codec", "type": "text"},
        {"key": "video.rate", "type": "number", "required": False},
        {"key": "name", "type": "text", "required": True},
        {"key": "required_flag", "type": "bool", "required": True},
        {"key": "enabled", "type": "bool"},
        {"key": "count", "type": "number"},
    ]
    values = {
        "video": {"codec": "", "rate": None}, "name": "", "required_flag": None,
        "enabled": False, "count": 0, "extra": {"text": "", "value": None},
    }
    assert prune_values(fields, values) == {
        "name": "", "required_flag": None, "enabled": False, "count": 0, "extra": {"text": "", "value": None},
    }
    assert values["video"] == {"codec": "", "rate": None}


def test_text_field_requires_text():
    fields = [{"key": "name", "type": "text"}, {"key": "title", "type": "text", "required": True}]
    for value in (5, True, ["Proxy"]):
        assert field_errors(fields, {"name": value, "title": value}) == {
            "name": "Ungültiger Wert", "title": "Ungültiger Wert",
        }
    assert field_errors(fields, {"name": "", "title": "Proxy"}) == {}
    assert field_errors(fields, {"name": None, "title": ""}) == {"title": "Pflichtfeld"}


def test_field_errors_only_validate_visible_input_fields():
    fields = [
        {"key": "enabled", "type": "bool"},
        {"key": "hidden", "type": "text", "required": True, "visible_if": {"enabled": [True]}},
        {"key": "hint", "type": "info", "required": True},
        {"key": "name", "type": "text", "required": True},
        {"key": "codec", "type": "select", "options": ["h264"]},
        {"key": "fast", "type": "bool"},
        {"key": "rate", "type": "number", "min": 1, "max": 5},
    ]
    assert field_errors(fields, {"enabled": False, "codec": "aac", "fast": 1, "rate": "2"}) == {
        "name": "Pflichtfeld", "codec": "Ungültige Auswahl", "fast": "Ungültiger Wert", "rate": "Ungültige Zahl",
    }
    for rate in (0, 6, float("nan"), True):
        assert field_errors(fields, {"name": "Proxy", "rate": rate}) == {"rate": "Ungültige Zahl"}
    for rate in (1, 5):
        assert field_errors(fields, {"name": "Proxy", "rate": rate}) == {}


@pytest.mark.parametrize("field", [
    {"type": "info", "text_from": "codec"},
    {"type": "text", "visible_if": [("codec", ["h264"])]},
    {"type": "text", "visible_if": {"codec": "h264"}},
    {"type": "text", "placement": "top"},
    {"type": "unknown"},
])
def test_catalog_rejects_invalid_profile_fields(field):
    descriptor = dict.fromkeys(required_keys)
    descriptor["profiles"] = [{
        "kind": "test", "label": "Test", "fields": [{"key": "hint", "label": "Hinweis", **field}],
    }]
    module = SimpleNamespace(__name__="test_module", MODULE=descriptor)
    with pytest.raises(CatalogError, match="^Modul test_module: ungültige profiles$"):
        build_catalog([module])


def test_catalog_preserves_valid_profile_field_metadata():
    fields = [
        {"key": "enabled", "label": "Aktiv", "type": "bool", "placement": "top"},
        {"key": "codec", "label": "Codec", "type": "select", "options": ["h264"], "section": "Video"},
        {"key": "hint", "label": "Hinweis", "type": "info", "text_from": "codec",
         "texts": {"h264": "H.264"}, "visible_if": {"enabled": [True]}, "section": "Video"},
    ]
    profiles = [{"kind": "test", "label": "Test", "fields": fields}]
    descriptor = dict.fromkeys(required_keys) | {"id": "test", "sort_order": 0, "profiles": profiles}
    module = SimpleNamespace(__name__="test_module", MODULE=descriptor)
    assert build_catalog([module])[0]["profiles"] == profiles


def test_optional_empty_condition_uses_default_for_visibility_and_pruning():
    fields = [
        {"key": "mode", "type": "select", "default": "keep", "options": ["keep", "hide"]},
        {"key": "detail", "type": "text", "required": True, "visible_if": {"mode": ["keep"]}},
    ]
    for values in ({"mode": "", "detail": "x"}, {"mode": None, "detail": "x"}, {"detail": "x"}):
        assert visible_fields(fields, values) == fields
        assert prune_values(fields, values) == {"detail": "x"}
        assert field_errors(fields, values) == {}


@pytest.mark.parametrize(("codec", "errors"), [
    ("H.264", {}),
    ("H.265", {}),
    ("Unbekannt", {"codec": "Ungültige Auswahl"}),
    (["H.264"], {"codec": "Ungültige Auswahl"}),
])
def test_field_errors_ignores_conditional_options(codec, errors):
    fields = [
        {"key": "container", "type": "text"},
        {"key": "codec", "type": "select", "options": ["H.264", "H.265"],
         "options_if": [{"if": {"container": ["MP4"]}, "options": ["H.264"]}]},
    ]
    assert field_errors(fields, {"container": "MP4", "codec": codec}) == errors
