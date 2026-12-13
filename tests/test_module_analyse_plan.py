"""Tests for analysis profiles, validation, and report planning."""

# IMPORTS
from pathlib import Path

import pytest

import marathon.modules.analyse as analyse
from marathon.modules.analyse import plan
from marathon.modules.analyse.plan import CheckResult


# FUNC
def _row(**values):
    return {"id": "r_one", "tool": "stream_specs", "profile": "video_1080p_10mbit", "must_fail": "Nein", **values}


def test_analyse_profiles_have_specified_names_and_values():
    assert plan.profile_names() == [
        "audio_aac_stereo", "hoerbarer_ton", "keine_stille", "ton_qualitaet", "video_1080p_10mbit",
        "video_1080p_1_5mbit_vbr", "video_1080p_5mbit",
    ]
    video = plan.load_profile("video_1080p_10mbit")
    assert video == {
        "tool": "stream_specs", "stream": "video", "width": 1920, "height": 1080, "scan": "progressive",
        "fps": [24, 25], "bitrate": {"min": "9M", "max": "11M"}, "bitrate_source": "file",
    }
    assert plan.load_profile("audio_aac_stereo")["channels"] == 2
    assert plan.load_profile("keine_stille")["window"] == "1s"


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ('tool = "stream_specs"\nstream = "video"\nunknown = 1\n', "Eintrag unbekannt: unknown"),
        ('tool = "stream_specs"\n', "Pflichtwert fehlt: stream"),
        ('tool = "not_a_tool"\n', "Prüftool unbekannt: not_a_tool"),
    ],
)
def test_load_profile_rejects_unknown_or_missing_entries(tmp_path, monkeypatch, contents, message):
    monkeypatch.setattr(plan, "profiles_dir", tmp_path)
    (tmp_path / "bad.toml").write_text(contents, encoding="utf-8")
    with pytest.raises(ValueError, match=f"Profil bad: {message}"):
        plan.load_profile("bad")


def test_load_profile_rejects_path_traversal():
    with pytest.raises(ValueError, match="Profil ../bad: Datei unbekannt"):
        plan.load_profile("../bad")


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"plan": []}, "1 bis 20 Prüfungen"),
        ({"plan": [None]}, "Prüfung 1: Kennung ungültig"),
        ({"plan": [_row(id="INVALID")]}, "Prüfung 1: Kennung ungültig"),
        ({"plan": [_row(), _row(id="r_one")]}, "Prüfung 2: Kennung ungültig"),
        ({"plan": [_row(tool="unknown")]}, "Prüfung 1: Prüftool unbekannt: unknown"),
        ({"plan": [_row(profile="missing")]}, "Prüfung 1: Profil unbekannt: missing"),
        ({"plan": [_row(tool="digital_silence")]}, "Prüfung 1: Profil passt nicht zum Prüftool"),
        ({"plan": [_row(must_fail="maybe")]}, "Prüfung 1: Ungültige Auswahl"),
    ],
)
def test_validate_settings_returns_specified_errors(settings, message):
    assert analyse.validate_settings(settings) == {"plan": message}


def test_validate_settings_rejects_more_than_twenty_checks():
    rows = [_row(id=f"r_{index}") for index in range(21)]
    assert analyse.validate_settings({"plan": rows}) == {"plan": "1 bis 20 Prüfungen"}


def test_prepare_job_settings_copies_settings_and_loads_plan_profiles():
    settings = {"plan": [_row(), _row(id="r_two", profile="keine_stille", tool="digital_silence")]}
    prepared = analyse.prepare_job_settings(settings)
    assert set(prepared["_profiles"]) == {"video_1080p_10mbit", "keine_stille"}
    assert "_profiles" not in settings


def test_prepare_job_settings_rejects_invalid_plan():
    with pytest.raises(ValueError, match="Prüfplan: 1 bis 20 Prüfungen"):
        analyse.prepare_job_settings({"plan": []})


def test_must_fail_converts_unexpected_pass_to_failure():
    record = plan.check_record("stream_specs", "video", True, CheckResult())
    assert record["status"] == "nicht bestanden"
    assert record["failures"] == [{"criterion": "must_fail", "expected": "nicht bestanden", "actual": "bestanden"}]


def test_must_fail_converts_expected_failure_to_pass_and_info():
    result = CheckResult(failures=({"criterion": "width", "expected": "1920", "actual": "1280", "stream": 0},))
    record = plan.check_record("stream_specs", "video", True, result)
    assert record["status"] == "bestanden"
    assert record["failures"] == []
    assert record["info"] == ["erwartet nicht bestanden: width Soll 1920 Ist 1280"]


def test_failure_log_is_capped_at_twenty_lines():
    lines = [f"failure {index}" for index in range(25)]
    result = plan.truncate_log(lines)
    assert len(result) == 20
    assert result[-1] == "… und 6 weitere"


@pytest.mark.parametrize(("tool", "required"), [
    ("audible_sound", {"threshold", "min_dynamics", "min_active", "window"}),
    ("sound_quality", {"threshold", "min_dynamics", "window", "min_high", "max_loudness", "max_true_peak"}),
])
@pytest.mark.parametrize("problem", ["missing", "unknown"])
def test_new_analyse_profiles_reject_missing_and_unknown_entries(tmp_path, monkeypatch, tool, required, problem):
    from marathon.modules.analyse import plan

    profile_dir = tmp_path / "profiles"
    profile_dir.mkdir()
    monkeypatch.setattr(plan, "profiles_dir", profile_dir)
    data = {"tool": tool} | {key: "-1" for key in required - {"tool"}}
    if problem == "missing":
        data.pop(sorted(required - {"tool"})[0])
    else:
        data["unexpected"] = "1"
    profile_text = "\n".join(f'{key} = "{value}"' for key, value in data.items()) + "\n"
    (profile_dir / "invalid.toml").write_text(profile_text, encoding="utf-8")
    with pytest.raises(ValueError, match="Profil invalid:"):
        plan.load_profile("invalid")
