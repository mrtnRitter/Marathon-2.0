"""Tests for analysis catalog integration, job setup, and result routing."""

# IMPORTS
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time
from types import ModuleType

import pytest

import marathon.modules.analyse as analyse
from marathon.modules import load_catalog
from marathon.modules._job import ModuleJob, RetryableError
from marathon.modules.analyse.plan import CheckResult
from analyse_media_fakes import FakeFFmpeg, FakeFFprobe


# FUNC
def _tools(tmp_path, monkeypatch):
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    return tools_dir, FakeFFprobe(tools_dir), FakeFFmpeg(tools_dir)


def _job(source, settings, tools_dir, *, progress=None):
    prepared = dict(settings)
    if "_profiles" not in prepared:
        row = prepared.get("plan", [{}])[0]
        ref = row.get("profile", {})
        if isinstance(ref, dict) and isinstance(ref.get("id"), str):
            prepared["_profiles"] = {ref["id"]: {"name": "Testprofil", "revision": ref.get("revision"),
                                                       "values": _profile_values(row.get("tool", "stream_specs"))}}
    return ModuleJob(str(source), prepared, threading.Event(), tool_path=lambda _: tools_dir, on_progress=progress)


def _install_checker(monkeypatch, result=None, callback=None):
    name = "tests.fake_analyse_checker"
    module = ModuleType(name)

    def check(probe, profile, media):
        if callback is not None:
            return callback(probe, profile, media)
        return result or CheckResult()

    module.check = check
    monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(analyse, "_tool_modules", {tool: name for tool in ("stream_specs", "digital_silence")})
    return module


def _profile_values(tool):
    if tool == "stream_specs":
        return {"tool": tool, "stream": "video", "width": 1920, "bitrate_source": "file"}
    if tool == "digital_silence":
        return {"tool": tool, "threshold": "-60dB", "min_active": "1%"}
    if tool == "audible_sound":
        return {"tool": tool, "threshold": "-60dB", "min_dynamics": "6dB", "min_active": "10%", "window": "2s"}
    return {"tool": tool, "threshold": "-60dB", "min_dynamics": "6dB", "window": "2s",
            "min_high": "-20dB", "max_loudness": "-22.5LUFS", "max_true_peak": "-1dBTP"}


def _settings(tool="stream_specs", profile=None, must_fail="Nein"):
    return {"plan": [{"id": "r_one", "tool": tool,
                       "profile": profile or {"id": "profile_1", "revision": 1}, "must_fail": must_fail}]}


def test_analyse_descriptor_is_catalogued_with_expected_fields():
    descriptor = next(spec for spec in load_catalog() if spec["id"] == "analyse")
    assert descriptor["execution"] == "worker"
    assert descriptor["sort_order"] == 75
    assert [output["id"] for output in descriptor["outputs"]] == ["passed", "failed", "error"]
    assert descriptor["settings"][0]["key"] == "plan"


def test_importing_module_catalog_and_analyse_does_not_import_numpy():
    code = "import sys; import marathon.modules; import marathon.modules.analyse; assert 'numpy' not in sys.modules"
    result = subprocess.run([sys.executable, "-c", code], text=True, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr


def test_run_routes_success_and_reports_progress(tmp_path, monkeypatch):
    tools_dir, probe, _ = _tools(tmp_path, monkeypatch)
    source = tmp_path / "asset.mp4"
    source.write_bytes(b"asset")
    _install_checker(monkeypatch, callback=lambda probe, profile, media: (media.report_progress(0.5), CheckResult())[1])
    updates = []
    result = analyse.run(_job(source, _settings(), tools_dir, progress=lambda done, rate, unit, eta: updates.append((done, unit))))
    assert result.output == "passed"
    assert result.log == ("Analyse bestanden: 1 Prüfungen",)
    assert result.report["passed"] is True
    assert result.report["checks"][0]["status"] == "bestanden"
    assert result.report["checks"][0]["profile"] == "Testprofil"
    assert (0.5, "x") in updates


def test_run_returns_error_when_profile_is_missing_from_job(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path, monkeypatch)
    source = tmp_path / "asset.mp4"
    source.touch()
    _install_checker(monkeypatch)
    settings = _settings()
    settings["_profiles"] = {}
    result = analyse.run(_job(source, settings, tools_dir))
    assert result.output == "error"
    assert result.log == ("Profil fehlt im Job: profile_1",)


def test_run_returns_error_when_check_tool_module_is_missing(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path, monkeypatch)
    source = tmp_path / "asset.mp4"
    source.touch()
    monkeypatch.setattr(analyse, "_tool_modules", {"stream_specs": "marathon.modules.analyse.not_installed"})
    result = analyse.run(_job(source, _settings(), tools_dir))
    assert result.output == "error"
    assert result.log == ("Prüftool fehlt: stream_specs",)


@pytest.mark.parametrize(
    ("must_fail", "tool_result", "output"),
    [
        ("Ja", CheckResult(), "failed"),
        ("Ja", CheckResult(failures=({"criterion": "width", "expected": "1920", "actual": "1280"},)), "passed"),
    ],
)
def test_run_applies_must_fail_both_directions(tmp_path, monkeypatch, must_fail, tool_result, output):
    tools_dir, _, _ = _tools(tmp_path, monkeypatch)
    source = tmp_path / "asset.mp4"
    source.touch()
    _install_checker(monkeypatch, tool_result)
    result = analyse.run(_job(source, _settings(must_fail=must_fail), tools_dir))
    assert result.output == output
    assert result.report["passed"] is (output == "passed")


def test_ffprobe_failure_returns_readable_report_without_running_check(tmp_path, monkeypatch):
    tools_dir, probe, _ = _tools(tmp_path, monkeypatch)
    probe.configure(monkeypatch, mode="error")
    source = tmp_path / "asset.mp4"
    source.touch()
    _install_checker(monkeypatch, callback=lambda *_: pytest.fail("check should not run"))
    result = analyse.run(_job(source, _settings(), tools_dir))
    assert result.output == "failed"
    failure = result.report["checks"][0]["failures"][0]
    assert failure == {"criterion": "lesbar", "expected": "ja", "actual": "last probe line"}
    assert "lesbar Soll ja Ist last probe line" in result.log[0]


def test_failed_checks_are_capped_to_twenty_log_lines(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path, monkeypatch)
    source = tmp_path / "asset.mp4"
    source.touch()
    failures = tuple({"criterion": f"c{index}", "expected": "yes", "actual": "no"} for index in range(25))
    _install_checker(monkeypatch, CheckResult(failures=failures))
    result = analyse.run(_job(source, _settings(), tools_dir))
    assert result.output == "failed"
    assert len(result.log) == 20
    assert result.log[-1] == "… und 6 weitere"


def test_missing_source_raises_specified_runtime_error(tmp_path):
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    with pytest.raises(RuntimeError, match="Datei nicht gefunden:"):
        analyse.run(_job(tmp_path / "missing.mp4", _settings(), tools_dir))


def test_ffmpeg_nonzero_exit_is_retryable_with_tool_and_profile_context(tmp_path, monkeypatch):
    tools_dir, _, ffmpeg = _tools(tmp_path, monkeypatch)
    ffmpeg.configure(monkeypatch, mode="error", pcm=struct.pack("<4f", 0.0, 0.0, 0.0, 0.0))
    source = tmp_path / "asset.mp4"
    source.touch()

    def decode(probe, profile, media):
        list(media.read_pcm(1, sample_rate=2, chunk_s=0.5))
        return CheckResult()

    _install_checker(monkeypatch, callback=decode)
    with pytest.raises(RetryableError, match=r"Analyse fehlgeschlagen: stream_specs\(Testprofil\): last ffmpeg line"):
        analyse.run(_job(source, _settings(), tools_dir))


def test_run_uses_prepared_profile_values_and_name(tmp_path, monkeypatch):
    tools_dir, _, _ = _tools(tmp_path, monkeypatch)
    source = tmp_path / "asset.mp4"
    source.touch()
    _install_checker(monkeypatch)
    settings = analyse.prepare_job_settings({
        **_settings(), "_profiles": {"profile_1": {"name": "Testprofil", "revision": 1,
                                                   "values": _profile_values("stream_specs")}},
    })
    job = _job(source, settings, tools_dir)
    assert analyse.run(job).output == "passed"


def test_run_reports_progress_at_most_once_per_second(tmp_path, monkeypatch):
    tools_dir, probe, _ = _tools(tmp_path, monkeypatch)
    probe.configure(monkeypatch, data={"format": {"duration": "1"}, "streams": []})
    source = tmp_path / "asset.mp4"
    source.touch()

    def emit_many_updates(probe_data, profile, media):
        for fraction in (0.1, 0.2, 0.3, 0.4):
            media.report_progress(fraction)
        return CheckResult()

    _install_checker(monkeypatch, callback=emit_many_updates)
    updates = []
    result = analyse.run(_job(source, _settings(), tools_dir, progress=lambda *values: updates.append(time.monotonic())))

    assert result.output == "passed"
    assert all(later - earlier >= 1 for earlier, later in zip(updates, updates[1:]))
