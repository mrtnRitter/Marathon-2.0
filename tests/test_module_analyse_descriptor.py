"""Contract tests for the analysis module descriptor and bundled profiles."""

# IMPORTS
from pathlib import Path
import re

import pytest

from marathon.modules.analyse import MODULE
from marathon.modules.analyse.plan import load_profile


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
            {"id": "r_video", "tool": "stream_specs", "profile": "video_1080p_10mbit", "must_fail": "Nein"},
            {"id": "r_audio", "tool": "stream_specs", "profile": "audio_aac_stereo", "must_fail": "Nein"},
            {"id": "r_silence", "tool": "digital_silence", "profile": "keine_stille", "must_fail": "Nein"},
        ],
        "help": "Alle Prüfungen laufen nacheinander; das Asset besteht, wenn jede Prüfung besteht",
        "columns": [
            {"key": "tool", "label": "Prüftool", "type": "select", "options": ["stream_specs", "digital_silence", "audible_sound", "sound_quality"]},
            {
                "key": "profile", "label": "Profil", "type": "select",
                "options": [
                    "audio_aac_stereo", "hoerbarer_ton", "keine_stille", "ton_qualitaet", "video_1080p_10mbit",
                    "video_1080p_1_5mbit_vbr", "video_1080p_5mbit",
                ],
            },
            {"key": "must_fail", "label": "Muss scheitern", "type": "select", "options": ["Nein", "Ja"]},
        ],
    }]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "video_1080p_10mbit",
            {
                "tool": "stream_specs", "stream": "video", "width": 1920, "height": 1080,
                "scan": "progressive", "fps": [24, 25],
                "bitrate": {"min": "9M", "max": "11M"}, "bitrate_source": "file",
            },
        ),
        (
            "video_1080p_5mbit",
            {
                "tool": "stream_specs", "stream": "video", "width": 1920, "height": 1080,
                "scan": "progressive", "fps": [24, 25],
                "bitrate": {"min": "4.5M", "max": "5.5M"}, "bitrate_source": "file",
            },
        ),
        (
            "video_1080p_1_5mbit_vbr",
            {
                "tool": "stream_specs", "stream": "video", "width": 1920, "height": 1080,
                "scan": "progressive", "fps": [24, 25],
                "bitrate": {"min": "1M", "max": "2M"}, "bitrate_source": "file",
            },
        ),
        (
            "audio_aac_stereo",
            {
                "tool": "stream_specs", "stream": "audio", "codec": "aac",
                "bitrate": {"min": "160k", "max": "400k"}, "channels": 2,
            },
        ),
        (
            "keine_stille",
            {"tool": "digital_silence", "threshold": "-60dB", "min_active": "1%", "window": "1s"},
        ),
        (
            "hoerbarer_ton",
            {"tool": "audible_sound", "threshold": "-60dB", "min_dynamics": "6dB",
             "min_active": "10%", "window": "2s"},
        ),
        (
            "ton_qualitaet",
            {"tool": "sound_quality", "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s",
             "min_high": "-20dB", "max_loudness": "-22.5LUFS", "max_true_peak": "-1dBTP"},
        ),
    ],
)
def test_analyse_profile_matches_spec(name, expected):
    assert load_profile(name) == expected


def test_server_and_runtime_pin_the_same_numpy_version():
    server = (root / "requirements/server.txt").read_text(encoding="utf-8")
    runtime = (root / "requirements/runtime.txt").read_text(encoding="utf-8")
    server_pins = re.findall(r"^numpy==.*$", server, flags=re.MULTILINE)
    runtime_pins = re.findall(r"^numpy==.*$", runtime, flags=re.MULTILINE)
    assert server_pins == ["numpy==2.3.5"]
    assert runtime_pins == server_pins
