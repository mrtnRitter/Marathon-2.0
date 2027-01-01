"""Contract tests for the analysis descriptor and measurement profiles."""

# IMPORTS
from pathlib import Path
import re

import pytest

from marathon.modules.analyse import MODULE, validate_profile


# CONFIG
root = Path(__file__).resolve().parents[1]


# TESTS
def test_analyse_descriptor_matches_measurement_spec():
    assert {key: MODULE[key] for key in (
        "id", "name", "category", "icon", "execution", "has_input", "sort_order", "description",
    )} == {
        "id": "analyse",
        "name": "Analyse",
        "category": "Medien",
        "icon": "shield-check",
        "execution": "worker",
        "has_input": True,
        "sort_order": 75,
        "description": "Misst die Datei des Assets nach dem Messplan des Presets.",
    }
    assert MODULE["outputs"] == [
        {"id": "measured", "label": "Gemessen", "description": "Strukturierte Messungen abgeschlossen"},
        {"id": "error", "label": "Fehler", "description": "Messung nach allen Versuchen nicht möglich"},
    ]
    assert MODULE["settings"] == [{
        "key": "plan",
        "label": "Messplan",
        "type": "rows",
        "row_id": True,
        "add_label": "Messung hinzufügen",
        "default": [{"id": "r_video", "tool": "stream_specs", "profile": None}],
        "help": "Alle Messungen laufen nacheinander und liefern strukturierte Messwerte.",
        "columns": [
            {"key": "tool", "label": "Messart", "type": "select", "options": [
                "stream_specs", "digital_silence", "audible_sound", "sound_quality", "channel_compare",
                "black_bars", "field_scan", "reference_frame",
            ]},
            {"key": "profile", "label": "Profil", "type": "profile", "profile_kind_from": "tool"},
        ],
    }]


def test_measurement_profiles_expose_only_measurement_parameters():
    assert [(item["kind"], item["label"]) for item in MODULE["profiles"]] == [
        ("stream_specs", "Stream-Eigenschaften"),
        ("digital_silence", "Digitale Stille"),
        ("audible_sound", "Hörbarer Ton"),
        ("sound_quality", "Tonqualität"),
        ("channel_compare", "Kanalvergleich"),
        ("black_bars", "Schwarzränder"),
        ("field_scan", "Feldabtastung"),
        ("reference_frame", "Referenzbild"),
    ]
    fields = {item["kind"]: [field["key"] for field in item["fields"]] for item in MODULE["profiles"]}
    assert fields == {
        "stream_specs": ["stream", "bitrate_source"],
        "digital_silence": ["threshold", "window"],
        "audible_sound": ["threshold", "min_dynamics", "window"],
        "sound_quality": ["threshold", "min_dynamics", "window"],
        "channel_compare": [],
        "black_bars": [],
        "field_scan": ["max_frames"],
        "reference_frame": ["reference_dir", "reference_name", "scan_seconds"],
    }
    assert all("must_fail" not in field["key"] for item in MODULE["profiles"] for field in item["fields"])


def test_validate_profile_accepts_measurement_values_and_rejects_old_criteria(tmp_path):
    valid = {
        "stream_specs": {"tool": "stream_specs", "stream": "video", "bitrate_source": "measured"},
        "digital_silence": {"tool": "digital_silence", "threshold": "-60dB", "window": "1s"},
        "audible_sound": {"tool": "audible_sound", "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s"},
        "sound_quality": {"tool": "sound_quality", "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s"},
        "channel_compare": {"tool": "channel_compare"},
        "black_bars": {"tool": "black_bars"},
        "field_scan": {"tool": "field_scan", "max_frames": 250},
        "reference_frame": {"tool": "reference_frame", "reference_dir": str(tmp_path),
                            "reference_name": "reference.png", "scan_seconds": 120},
    }
    assert all(validate_profile(kind, value) == {} for kind, value in valid.items())
    assert validate_profile("stream_specs", {**valid["stream_specs"], "width": 1920}) == {
        "width": "Eintrag unbekannt",
    }
    assert validate_profile("digital_silence", {**valid["digital_silence"], "min_active": "1%"}) == {
        "min_active": "Eintrag unbekannt",
    }


@pytest.mark.parametrize(("kind", "values", "expected_key"), [
    ("digital_silence", {"tool": "digital_silence", "threshold": "0dB", "window": "1s"}, "threshold"),
    ("audible_sound", {"tool": "audible_sound", "threshold": "-60dB", "min_dynamics": "0dB", "window": "2s"}, "min_dynamics"),
    ("sound_quality", {"tool": "sound_quality", "threshold": "-60dB", "min_dynamics": "6dB", "window": "11s"}, "window"),
    ("field_scan", {"tool": "field_scan", "max_frames": 251}, "max_frames"),
    ("field_scan", {"tool": "field_scan", "max_frames": True}, "max_frames"),
    ("reference_frame", {"tool": "reference_frame", "reference_dir": "/tmp", "reference_name": "reference.png", "scan_seconds": 121}, "scan_seconds"),
    ("reference_frame", {"tool": "reference_frame", "reference_dir": "/tmp", "reference_name": "../escape.png", "scan_seconds": 1}, "reference_name"),
])
def test_validate_profile_rejects_invalid_measurement_ranges(kind, values, expected_key):
    assert expected_key in validate_profile(kind, values)


def test_server_and_runtime_pin_the_same_numpy_version():
    server = (root / "requirements/server.txt").read_text(encoding="utf-8")
    runtime = (root / "requirements/runtime.txt").read_text(encoding="utf-8")
    server_pins = re.findall(r"^numpy==.*$", server, flags=re.MULTILINE)
    runtime_pins = re.findall(r"^numpy==.*$", runtime, flags=re.MULTILINE)
    assert server_pins == ["numpy==2.3.5"]
    assert runtime_pins == server_pins
