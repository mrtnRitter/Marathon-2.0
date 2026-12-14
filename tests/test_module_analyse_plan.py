"""Tests for analysis profiles, validation, and report planning."""

# IMPORTS
from pathlib import Path

import pytest

import marathon.modules.analyse as analyse
from marathon.modules.analyse import plan
from marathon.modules.analyse.plan import CheckResult


# FUNC
def _profile_values(tool="stream_specs"):
    if tool == "stream_specs":
        return {"tool": tool, "stream": "video", "bitrate_source": "file", "width": 1920}
    if tool == "digital_silence":
        return {"tool": tool, "threshold": "-60dB", "min_active": "1%"}
    if tool == "audible_sound":
        return {"tool": tool, "threshold": "-60dB", "min_dynamics": "6dB", "min_active": "10%", "window": "2s"}
    return {"tool": tool, "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s",
            "min_high": "-20dB", "max_loudness": "-22.5LUFS", "max_true_peak": "-1dBTP"}


def _row(**values):
    return {"id": "r_one", "tool": "stream_specs", "profile": {"id": "p1", "revision": 1}, "must_fail": "Nein", **values}


def test_check_profile_accepts_standard_values_and_rejects_missing_required_value():
    values = _profile_values()
    assert plan.check_profile(values, "stream_specs") == values
    assert analyse.validate_profile("stream_specs", values) == {}
    assert analyse.validate_profile("stream_specs", {"tool": "stream_specs"}) == {"stream": "Pflichtwert fehlt"}



def test_validate_profile_checks_select_number_and_required_fields():
    values = _profile_values()
    values["stream"] = "image"
    assert analyse.validate_profile("stream_specs", values) == {"stream": "Ungültige Auswahl"}
    values = _profile_values()
    values["width"] = 0
    assert analyse.validate_profile("stream_specs", values) == {"width": "Zahl erwartet"}
    values = _profile_values()
    del values["stream"]
    assert analyse.validate_profile("stream_specs", values) == {"stream": "Pflichtwert fehlt"}


def test_validate_profile_checks_bitrate_and_converts_fps_list():
    values = _profile_values()
    values["bitrate"] = {"min": "bad"}
    assert analyse.validate_profile("stream_specs", values) == {"bitrate.min": "Ungültige Bitrate"}
    values["bitrate"] = {"max": "bad"}
    assert analyse.validate_profile("stream_specs", values) == {"bitrate.max": "Ungültige Bitrate"}
    values = _profile_values()
    values["fps"] = "24,25.5"
    assert analyse.validate_profile("stream_specs", values) == {}
    assert plan.check_profile(values, "stream_specs")["fps"] == [24, 25.5]
    values["fps"] = "24,not-a-number"
    assert analyse.validate_profile("stream_specs", values) == {"fps": "Ungültiger Wert"}


@pytest.mark.parametrize(("kind", "key"), [
    ("digital_silence", "threshold"), ("digital_silence", "min_active"), ("digital_silence", "window"),
    ("audible_sound", "threshold"), ("audible_sound", "min_dynamics"),
    ("audible_sound", "min_active"), ("audible_sound", "window"),
    ("sound_quality", "threshold"), ("sound_quality", "min_dynamics"), ("sound_quality", "window"),
    ("sound_quality", "min_high"), ("sound_quality", "max_loudness"), ("sound_quality", "max_true_peak"),
])
def test_validate_profile_uses_tool_value_parsers(kind, key):
    values = _profile_values(kind)
    values[key] = "not-a-value"
    assert analyse.validate_profile(kind, values) == {key: "Ungültiger Wert"}


def test_validate_profile_requires_tool_to_match_kind():
    assert analyse.validate_profile("stream_specs", _profile_values("digital_silence")) == {
        "tool": "Prüftool passt nicht zur Profilart",
    }


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"plan": []}, "1 bis 20 Prüfungen"),
        ({"plan": [None]}, "Prüfung 1: Kennung ungültig"),
        ({"plan": [_row(id="INVALID")]}, "Prüfung 1: Kennung ungültig"),
        ({"plan": [_row(), _row(id="r_one")]}, "Prüfung 2: Kennung ungültig"),
        ({"plan": [_row(tool="unknown")]}, "Prüfung 1: Prüftool unbekannt: unknown"),
        ({"plan": [_row(profile="missing")]}, "Prüfung 1: Profil fehlt"),
        ({"plan": [_row(must_fail="maybe")]}, "Prüfung 1: Ungültige Auswahl"),
    ],
)
def test_validate_settings_returns_specified_errors(settings, message):
    assert analyse.validate_settings(settings) == {"plan": message}


def test_validate_settings_rejects_more_than_twenty_checks():
    rows = [_row(id=f"r_{index}") for index in range(21)]
    assert analyse.validate_settings({"plan": rows}) == {"plan": "1 bis 20 Prüfungen"}


def test_prepare_job_settings_copies_settings_and_loads_plan_profiles():
    settings = {"plan": [_row()], "_profiles": {"p1": {"name": "Video", "revision": 1, "values": _profile_values()}}}
    prepared = analyse.prepare_job_settings(settings)
    assert prepared == settings and prepared is not settings


def test_prepare_job_settings_rejects_invalid_plan():
    with pytest.raises(ValueError, match="Prüfplan: 1 bis 20 Prüfungen"):
        analyse.prepare_job_settings({"plan": []})


def test_prepare_job_settings_rejects_missing_profile_snapshot():
    with pytest.raises(ValueError, match="Profil fehlt: p1"):
        analyse.prepare_job_settings({"plan": [_row()]})


def test_validate_profile_refs_reports_unknown_profile_and_wrong_tool():
    lookup = lambda profile_id: {"kind": "stream_specs", "name": "Video", "revisions": {1}} if profile_id == "p1" else None
    assert analyse.validate_profile_refs({"plan": [_row(profile={"id": "missing", "revision": 1})]}, lookup) == {
        "plan": "Prüfung 1: Profil unbekannt",
    }
    row = _row(tool="digital_silence")
    assert analyse.validate_profile_refs({"plan": [row]}, lookup) == {
        "plan": "Prüfung 1: Profil passt nicht zum Prüftool",
    }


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

