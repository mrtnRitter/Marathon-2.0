"""Tests for analysis profiles, validation, and report planning."""

# IMPORTS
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


def _measurement_profile_values(tool="stream_specs"):
    return {
        "stream_specs": {"tool": tool, "stream": "video", "bitrate_source": "file"},
        "digital_silence": {"tool": tool, "threshold": "-60dB", "window": "1s"},
        "audible_sound": {"tool": tool, "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s"},
        "sound_quality": {"tool": tool, "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s"},
    }[tool]


def _row(**values):
    return {"id": "r_one", "tool": "stream_specs", "profile": {"id": "p1", "revision": 1}, **values}


def test_check_profile_accepts_standard_values_and_rejects_missing_required_value():
    legacy_values = _profile_values()
    assert plan.check_profile(legacy_values, "stream_specs") == legacy_values
    values = _measurement_profile_values()
    assert analyse.validate_profile("stream_specs", values) == {}
    assert analyse.validate_profile("stream_specs", {"tool": "stream_specs"}) == {"stream": "Pflichtwert fehlt"}


def test_validate_profile_checks_select_number_and_required_fields():
    values = _measurement_profile_values()
    values["stream"] = "image"
    assert analyse.validate_profile("stream_specs", values) == {"stream": "Ungültige Auswahl"}
    values = {"tool": "field_scan", "max_frames": "250"}
    assert analyse.validate_profile("field_scan", values) == {"max_frames": "Zahl erwartet"}
    values = {"tool": "field_scan", "max_frames": 0}
    assert analyse.validate_profile("field_scan", values) == {"max_frames": "Zahl außerhalb des zulässigen Bereichs"}
    assert analyse.validate_profile("stream_specs", {"tool": "stream_specs"}) == {"stream": "Pflichtwert fehlt"}


def test_check_profile_parses_legacy_fps_without_workflow_support():
    values = _profile_values()
    values["fps"] = "24,25.5"
    assert plan.check_profile(values, "stream_specs")["fps"] == [24, 25.5]
    values["fps"] = "24,not-a-number"
    with pytest.raises(ValueError, match="fps: Ungültiger Wert"):
        plan.check_profile(values, "stream_specs")


@pytest.mark.parametrize(("kind", "key"), [
    ("digital_silence", "threshold"), ("digital_silence", "window"),
    ("audible_sound", "threshold"), ("audible_sound", "min_dynamics"), ("audible_sound", "window"),
    ("sound_quality", "threshold"), ("sound_quality", "min_dynamics"), ("sound_quality", "window"),
])
def test_validate_profile_uses_tool_value_parsers(kind, key):
    values = _measurement_profile_values(kind)
    values[key] = "not-a-value"
    assert analyse.validate_profile(kind, values) == {key: "Ungültiger Wert"}


@pytest.mark.parametrize(("kind", "key"), [
    ("digital_silence", "min_active"), ("audible_sound", "min_active"),
    ("sound_quality", "min_high"), ("sound_quality", "max_loudness"), ("sound_quality", "max_true_peak"),
])
def test_validate_profile_rejects_legacy_measurement_criteria(kind, key):
    values = _measurement_profile_values(kind)
    values[key] = "legacy-value"
    assert analyse.validate_profile(kind, values) == {key: "Eintrag unbekannt"}


def test_validate_profile_requires_tool_to_match_kind():
    assert analyse.validate_profile("stream_specs", _measurement_profile_values("digital_silence")) == {
        "tool": "Messart passt nicht zur Profilart",
    }


@pytest.mark.parametrize(
    ("settings", "message"),
    [
        ({"plan": []}, "1 bis 20 Messungen"),
        ({"plan": [None]}, "Messung 1: Kennung ungültig"),
        ({"plan": [_row(id="INVALID")]}, "Messung 1: Kennung ungültig"),
        ({"plan": [_row(), _row(id="r_one")]}, "Messung 2: Kennung ungültig"),
        ({"plan": [_row(tool="unknown")]}, "Messung 1: Messart unbekannt: unknown"),
        ({"plan": [_row(profile="missing")]}, "Messung 1: Profil fehlt"),
        ({"plan": [_row(must_fail="maybe")]}, "Messung 1: Eintrag unbekannt: must_fail"),
    ],
)
def test_validate_settings_returns_specified_errors(settings, message):
    assert analyse.validate_settings(settings) == {"plan": message}


def test_validate_settings_rejects_more_than_twenty_checks():
    rows = [_row(id=f"r_{index}") for index in range(21)]
    assert analyse.validate_settings({"plan": rows}) == {"plan": "1 bis 20 Messungen"}


def test_prepare_job_settings_copies_settings_and_loads_plan_profiles():
    settings = {"plan": [_row()], "_profiles": {"p1": {"name": "Video", "revision": 1,
                "values": _measurement_profile_values()}}}
    prepared = analyse.prepare_job_settings(settings)
    assert prepared == settings and prepared is not settings


def test_prepare_job_settings_rejects_invalid_plan():
    with pytest.raises(ValueError, match="Messplan: 1 bis 20 Messungen"):
        analyse.prepare_job_settings({"plan": []})


def test_prepare_job_settings_rejects_missing_profile_snapshot():
    with pytest.raises(ValueError, match="Profil fehlt: p1"):
        analyse.prepare_job_settings({"plan": [_row()]})


def test_validate_profile_refs_reports_unknown_profile_and_wrong_tool():
    lookup = lambda profile_id: {"kind": "stream_specs", "name": "Video", "revisions": {1}} if profile_id == "p1" else None
    assert analyse.validate_profile_refs({"plan": [_row(profile={"id": "missing", "revision": 1})]}, lookup) == {
        "plan": "Messung 1: Profil unbekannt",
    }
    row = _row(tool="digital_silence")
    assert analyse.validate_profile_refs({"plan": [row]}, lookup) == {
        "plan": "Messung 1: Profil passt nicht zur Messart",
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
