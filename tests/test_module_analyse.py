"""Tests for analysis measurement registration, profile resolution, and routing."""

# IMPORTS
from pathlib import Path
import subprocess
import sys
import threading
from types import ModuleType

import pytest

import marathon.modules.analyse as analyse
from marathon.modules import load_catalog
from marathon.modules._job import ModuleJob
from analyse_media_fakes import FakeFFmpeg, FakeFFprobe


# FUNC
def _tools(tmp_path):
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    return tools_dir, FakeFFprobe(tools_dir), FakeFFmpeg(tools_dir)


def _profile_values(tool, tmp_path=None):
    if tool == "stream_specs":
        return {"tool": tool, "stream": "video", "bitrate_source": "file"}
    if tool == "digital_silence":
        return {"tool": tool, "threshold": "-60dB", "window": "1s"}
    if tool in {"audible_sound", "sound_quality"}:
        return {"tool": tool, "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s"}
    if tool in {"channel_compare", "black_bars"}:
        return {"tool": tool}
    if tool == "field_scan":
        return {"tool": tool, "max_frames": 250}
    if tool == "reference_frame":
        return {"tool": tool, "reference_dir": str(tmp_path or Path("/tmp")),
                "reference_name": "reference.png", "scan_seconds": 20}
    raise AssertionError(tool)


def _row(tool, row_id="r_one", profile_id="profile_1"):
    return {"id": row_id, "tool": tool, "profile": {"id": profile_id, "revision": 1}}


def _settings(*rows):
    return {"plan": list(rows)}


def _snapshots(rows, tmp_path=None):
    return {
        row["profile"]["id"]: {
            "name": f"{row['tool']} profile", "revision": row["profile"]["revision"],
            "values": _profile_values(row["tool"], tmp_path),
        }
        for row in rows
    }


def _job(source, settings, tools_dir, *, metadata=None):
    return ModuleJob(str(source), settings, threading.Event(), tool_path=lambda _: tools_dir,
                     metadata=metadata or {})


def _install_measurements(monkeypatch, tool_ids, callback):
    module_name = "tests.fake_analysis_measurements"
    module = ModuleType(module_name)
    for function_name in {
        "measure", "measure_audible_sound", "measure_sound_quality", "measure_channel_compare",
        "measure_black_bars", "measure_reference_frame",
    }:
        setattr(module, function_name, callback)
    monkeypatch.setitem(sys.modules, module_name, module)
    monkeypatch.setattr(analyse, "_tool_modules", {tool: module_name for tool in tool_ids})
    return module


def test_analyse_descriptor_is_catalogued_with_only_measurement_outputs():
    descriptor = next(spec for spec in load_catalog() if spec["id"] == "analyse")
    assert descriptor["execution"] == "worker"
    assert [output["id"] for output in descriptor["outputs"]] == ["measured", "error"]
    assert descriptor["settings"][0]["key"] == "plan"
    assert "must_fail" not in repr(descriptor)


def test_importing_module_catalog_and_analyse_does_not_import_numpy():
    code = "import sys; import marathon.modules; import marathon.modules.analyse; assert 'numpy' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr


def test_run_merges_stream_and_audio_measurements_in_one_finding(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    rows = [_row("stream_specs", "r_video", "video_profile"),
            _row("digital_silence", "r_audio", "audio_profile")]
    settings = {**_settings(*rows), "_profiles": _snapshots(rows, tmp_path)}

    def measure(probe, profile, media):
        if profile["tool"] == "stream_specs":
            return {"tracks": [{"track_index": 0, "stream_index": 0, "width": 1920}]}
        assert profile == {"tool": "digital_silence", "threshold": "-60dB", "window": "1s"}
        return {"tracks": [{"track_index": 0, "stream_index": 1, "channels": 2}]}

    _install_measurements(monkeypatch, ("stream_specs", "digital_silence"), measure)
    result = analyse.run(_job(source, settings, tools_dir, metadata={"silence_expected": True}))

    assert result.output == "measured"
    findings = result.metadata["analysis"]
    assert set(findings) == {"source", "video", "audio"}
    assert findings["video"]["tracks"][0]["width"] == 1920
    assert findings["audio"]["tracks"][0]["channels"] == 2
    assert "must_fail" not in repr(findings)


def test_run_does_not_measure_reference_when_absent_from_plan(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    row = _row("stream_specs")
    settings = {**_settings(row), "_profiles": _snapshots([row], tmp_path)}
    called = []

    def measure(probe, profile, media):
        called.append(profile["tool"])
        return {"tracks": []}

    _install_measurements(monkeypatch, ("stream_specs",), measure)

    result = analyse.run(_job(source, settings, tools_dir))

    assert result.output == "measured"
    assert called == ["stream_specs"]
    assert set(result.metadata["analysis"]) == {"source", "video"}
    assert "ffe" not in result.metadata["analysis"]


def test_run_measures_reference_without_fachmetadata(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    row = _row("reference_frame")
    settings = {**_settings(row), "_profiles": _snapshots([row], tmp_path)}
    _install_measurements(monkeypatch, ("reference_frame",),
                          lambda *_: {"similarity": 0.9, "time_s": 1.2, "samples": 4, "stream_index": 0})

    result = analyse.run(_job(source, settings, tools_dir))

    assert result.output == "measured"
    reference_frame = result.metadata["analysis"]["reference_frame"]
    assert {key: reference_frame[key] for key in ("similarity", "time_s", "samples", "stream_index")} == {
        "similarity": 0.9, "time_s": 1.2, "samples": 4, "stream_index": 0,
    }
    assert reference_frame["tracks"] == []
    assert "ffe" not in result.metadata["analysis"]


def test_measurement_failure_returns_error_without_findings(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    row = _row("stream_specs")
    settings = {**_settings(row), "_profiles": _snapshots([row], tmp_path)}
    _install_measurements(monkeypatch, ("stream_specs",),
                          lambda *_: (_ for _ in ()).throw(ValueError("invalid measurement")))

    result = analyse.run(_job(source, settings, tools_dir))

    assert result.output == "error"
    assert result.metadata is None


def test_validate_settings_keeps_unique_row_ids_and_rejects_removed_fields():
    rows = [_row("stream_specs", f"r_{index}", f"profile_{index}") for index in range(20)]
    assert analyse.validate_settings(_settings(*rows)) == {}
    assert analyse.validate_settings(_settings(*rows, _row("stream_specs", "r_20", "profile_20"))) == {
        "plan": "1 bis 20 Messungen",
    }
    assert analyse.validate_settings(_settings(_row("stream_specs"), _row("stream_specs"))) == {
        "plan": "Messung 2: Kennung ungültig",
    }
    assert analyse.validate_settings({"plan": [_row("stream_specs") | {"must_fail": "Nein"}]}) == {
        "plan": "Messung 1: Eintrag unbekannt: must_fail",
    }


def test_validate_profile_refs_keeps_server_revision_and_kind():
    row = _row("field_scan")
    settings = _settings(row)
    lookup = lambda profile_id: {"kind": "field_scan", "revisions": {1}}
    assert analyse.validate_profile_refs(settings, lookup) == {}
    assert analyse.validate_profile_refs(settings, lambda _: {"kind": "field_scan", "revisions": {2}}) == {
        "plan": "Messung 1: Profil unbekannt",
    }
    assert analyse.validate_profile_refs(settings, lambda _: {"kind": "stream_specs", "revisions": {1}}) == {
        "plan": "Messung 1: Profil passt nicht zur Messart",
    }


def test_prepare_job_settings_validates_measurement_profile_before_job(tmp_path):
    row = _row("field_scan")
    settings = {**_settings(row), "_profiles": _snapshots([row], tmp_path)}
    settings["_profiles"]["profile_1"]["values"]["max_frames"] = 251

    with pytest.raises(ValueError, match="max_frames"):
        analyse.prepare_job_settings(settings)


def test_prepare_job_settings_requires_matching_profile_revision(tmp_path):
    row = _row("stream_specs")
    settings = {**_settings(row), "_profiles": _snapshots([row], tmp_path)}
    settings["_profiles"]["profile_1"]["revision"] = 2

    with pytest.raises(ValueError, match="Profilstand fehlt"):
        analyse.prepare_job_settings(settings)


def test_run_reports_missing_server_resolved_profile_as_error(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    row = _row("stream_specs")
    settings = _settings(row)
    _install_measurements(monkeypatch, ("stream_specs",), lambda *_: pytest.fail("measurement must not run"))

    result = analyse.run(_job(source, settings, tools_dir))

    assert result.output == "error"
    assert result.metadata is None
