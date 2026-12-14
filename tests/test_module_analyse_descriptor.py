"""Contract tests for the analysis module descriptor and bundled profiles."""

# IMPORTS
from pathlib import Path
import re

import pytest

from marathon.modules.analyse import MODULE, validate_profile


# CONFIG
root = Path(__file__).resolve().parents[1]


# TESTS
def test_analyse_descriptor_matches_spec():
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
        "description": "Prüft die Datei des Assets nach dem Prüfplan des Presets.",
    }
    assert MODULE["outputs"] == [
        {"id": "passed", "label": "Bestanden", "description": "Alle Prüfungen bestanden"},
        {
            "id": "failed", "label": "Nicht bestanden", "description": "Mindestens eine Prüfung nicht bestanden",
            "fail_unconnected": True,
        },
        {"id": "error", "label": "Fehler", "description": "Prüfung nach allen Versuchen nicht möglich"},
    ]
    assert MODULE["settings"] == [{
        "key": "plan",
        "label": "Prüfplan",
        "type": "rows",
        "row_id": True,
        "add_label": "Prüfung hinzufügen",
        "default": [
            {"id": "r_video", "tool": "stream_specs", "profile": None, "must_fail": "Nein"},
        ],
        "help": "Alle Prüfungen laufen nacheinander; das Asset besteht, wenn jede Prüfung besteht",
        "columns": [
            {"key": "tool", "label": "Prüftool", "type": "select", "options": ["stream_specs", "digital_silence", "audible_sound", "sound_quality"]},
            {"key": "profile", "label": "Profil", "type": "profile", "profile_kind_from": "tool"},
            {"key": "must_fail", "label": "Muss scheitern", "type": "select", "options": ["Nein", "Ja"]},
        ],
    }]


def test_analyse_profiles_match_the_database_profile_contract():
    assert [(item["kind"], item["label"]) for item in MODULE["profiles"]] == [
        ("stream_specs", "Stream-Eigenschaften"),
        ("digital_silence", "Digitale Stille"),
        ("audible_sound", "Hörbarer Ton"),
        ("sound_quality", "Tonqualität"),
    ]
    values = {
        "stream_specs": {"tool": "stream_specs", "stream": "video", "bitrate_source": "file", "width": 1920,
                         "height": 1080, "scan": "progressive", "fps": "24,25", "bitrate": {"min": "9M", "max": "11M"}},
        "digital_silence": {"tool": "digital_silence", "threshold": "-60dB", "min_active": "1%", "window": "1s"},
        "audible_sound": {"tool": "audible_sound", "threshold": "-60dB", "min_dynamics": "6dB",
                          "min_active": "10%", "window": "2s"},
        "sound_quality": {"tool": "sound_quality", "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s",
                          "min_high": "-20dB", "max_loudness": "-22.5LUFS", "max_true_peak": "-1dBTP"},
    }
    assert all(validate_profile(kind, data) == {} for kind, data in values.items())


def test_server_and_runtime_pin_the_same_numpy_version():
    server = (root / "requirements/server.txt").read_text(encoding="utf-8")
    runtime = (root / "requirements/runtime.txt").read_text(encoding="utf-8")
    server_pins = re.findall(r"^numpy==.*$", server, flags=re.MULTILINE)
    runtime_pins = re.findall(r"^numpy==.*$", runtime, flags=re.MULTILINE)
    assert server_pins == ["numpy==2.3.5"]
    assert runtime_pins == server_pins
