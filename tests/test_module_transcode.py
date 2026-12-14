"""Tests for the worker-side transcode module."""

# IMPORTS
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time

import pytest

import marathon.modules.transcode as transcode
from marathon.modules import load_catalog, profile_refs
from marathon.modules._job import JobStopped, ModuleJob, RetryableError


# FUNC
def _profile_values(bitrate="10M", maxrate="10.5M", bufsize="20M"):
    return {
        "container": "mp4", "faststart": True,
        "video": {"profile": "high", "pix_fmt": "yuv420p", "color": "bt709", "bitrate": bitrate,
                  "maxrate": maxrate, "bufsize": bufsize, "x264_preset": "medium", "frame": "1920x1080"},
        "nvenc": {"preset": "p5", "tune": "hq", "rc": "vbr"},
        "audio": {"codec": "aac", "bitrate": "320k", "sample_rate": 48000, "layout": "stereo"},
    }


def _settings(target_dir: Path, *, encoder: str = "CPU") -> dict:
    return {
        "renditions": [
            {"id": "r_10", "name": "10 Mbit", "profile": {"id": "p10", "revision": 1}},
            {"id": "r_5", "name": "5 Mbit", "profile": {"id": "p5", "revision": 1}},
            {"id": "r_1_5", "name": "1.5 Mbit VBR", "profile": {"id": "p15", "revision": 1}},
        ],
        "target": {"location": "local", "worker_id": "wrk_1", "path": str(target_dir)},
        "name_pattern": "{name}_{rendition}",
        "encoder": encoder,
    }


def _job(
    source: Path, settings: dict, tools_dir: Path, stop: threading.Event | None = None, on_progress=None
) -> ModuleJob:
    job_settings = dict(settings)
    job_settings.setdefault("_profiles", {
        "p10": {"name": "Proxy 10 Mbit", "revision": 1, "values": _profile_values()},
        "p5": {"name": "Proxy 5 Mbit", "revision": 1, "values": _profile_values("5M", "5.25M", "10M")},
        "p15": {"name": "Proxy 1.5 Mbit VBR", "revision": 1, "values": _profile_values("1.5M", "3M", "3M")},
    })
    return ModuleJob(
        str(source), job_settings, stop or threading.Event(),
        tool_path=lambda name: tools_dir,
        on_progress=on_progress,
    )


def _tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    marker = tmp_path / "ffmpeg-runs.txt"
    pid_file = tmp_path / "ffmpeg.pid"
    monkeypatch.setenv("FAKE_FFMPEG_MARKER", str(marker))
    monkeypatch.setenv("FAKE_FFMPEG_PID", str(pid_file))
    monkeypatch.setenv("FAKE_FFMPEG_MODE", "success")
    monkeypatch.setenv("FAKE_FFPROBE_MODE", "success")
    ffprobe = tools_dir / "ffprobe"
    ffprobe.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "mode = os.environ.get('FAKE_FFPROBE_MODE', 'success')\n"
        "if mode == 'error':\n"
        "    print('probe detail', file=sys.stderr); print('last probe line', file=sys.stderr); raise SystemExit(1)\n"
        "data = {'streams': [{'codec_type': 'video', 'width': 1280, 'height': 720, 'sample_aspect_ratio': '1:1', 'duration': '2'}], 'format': {'duration': '2'}}\n"
        "if mode == 'no_video': data['streams'] = [{'codec_type': 'audio', 'channels': 2, 'channel_layout': 'stereo'}]\n"
        "print(json.dumps(data))\n",
        encoding="utf-8",
    )
    ffmpeg = tools_dir / "ffmpeg"
    ffmpeg.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib, sys, time\n"
        "args = sys.argv[1:]\n"
        "probe = '-frames:v' in args and 'h264_nvenc' in args\n"
        "if probe:\n"
        "    raise SystemExit(0)\n"
        "if os.environ.get('FAKE_NVENC_FAIL') == '1' and 'h264_nvenc' in args: print('No NVENC capable devices found', file=sys.stderr); raise SystemExit(1)\n"        "with open(os.environ['FAKE_FFMPEG_MARKER'], 'a', encoding='utf-8') as marker: marker.write('run\\n')\n"
        "pathlib.Path(os.environ['FAKE_FFMPEG_PID']).write_text(str(os.getpid()))\n"
        "parts = [pathlib.Path(arg) for arg in args if arg.endswith('.part')]\n"
        "for part in parts: part.write_bytes(b'partial')\n"
        "mode = os.environ.get('FAKE_FFMPEG_MODE', 'success')\n"
        "if mode == 'hang':\n"
        "    while True: time.sleep(0.05)\n"
        "if mode == 'temporary': print('temporary failure', file=sys.stderr); raise SystemExit(1)\n"
        "if mode == 'permanent': print('unknown encoder: bad', file=sys.stderr); raise SystemExit(1)\n"
        "for part in parts: part.write_bytes(b'encoded')\n"
        "if os.environ.get('FAKE_FFMPEG_PROGRESS') == '1':\n"
        "    print('out_time_us=1000000\\nfps=24.0\\nspeed=0.50x\\nprogress=continue', flush=True)\n"
        "    print('out_time_us=2000000\\nfps=30.0\\nspeed=2.00x\\nprogress=end', flush=True)\n"
        "else: print('out_time_ms=1000\\nprogress=end', flush=True)\n",
        encoding="utf-8",
    )
    ffprobe.chmod(0o755)
    ffmpeg.chmod(0o755)
    return tools_dir, marker


def _source(tmp_path: Path) -> Path:
    source = tmp_path / "master.mov"
    source.write_bytes(b"master")
    return source


# TESTS
def test_prepare_job_settings_includes_profile_values():
    settings = {
        "renditions": [{"id": "r_one", "name": "One", "profile": {"id": "p5", "revision": 1}}],
        "target": {"location": "local", "worker_id": "wrk_1", "path": "/tmp/proxies"},
        "name_pattern": "{name}_{rendition}", "encoder": "CPU",
        "_profiles": {"p5": {"name": "Proxy", "revision": 1, "values": _profile_values("5M", "5.25M", "10M")}},
    }
    prepared = transcode.prepare_job_settings(settings)
    assert prepared == settings
    assert prepared is not settings


def test_transcode_is_catalogued_with_dynamic_outputs():
    catalog_item = next(item for item in load_catalog() if item["id"] == "transcode")
    assert catalog_item["outputs_from"] == transcode.MODULE["outputs_from"]
    assert transcode.MODULE["outputs_from"] == {
        "setting": "renditions",
        "label_key": "name",
        "description": "Proxy dieser Rendition läuft als neues Asset weiter",
    }
    rendition_setting = next(item for item in transcode.MODULE["settings"] if item["key"] == "renditions")
    assert rendition_setting["type"] == "rows"
    assert rendition_setting["row_id"] is True
    assert rendition_setting["add_label"] == "Rendition hinzufügen"
    assert rendition_setting["columns"] == [
        {"key": "name", "label": "Name", "type": "text"},
        {"key": "profile", "label": "Profil", "type": "profile", "profile_kind": "transcode"},
    ]



def test_profile_refs_and_profile_reference_validation():
    settings = {"renditions": [
        {"id": "r_one", "profile": {"id": "p1", "revision": 1}},
        {"id": "r_two", "profile": {"id": "p2", "revision": 3}},
        {"id": "r_three", "profile": {"id": "p1", "revision": 1}},
        {"id": "r_four", "profile": {"id": "p3", "revision": True}},
    ]}
    assert profile_refs("transcode", settings) == [
        {"id": "p1", "revision": 1}, {"id": "p2", "revision": 3},
    ]
    assert transcode.validate_profile_refs(settings, lambda _: None) == {
        "renditions": "Rendition 1: Profil unbekannt",
    }
    lookup = lambda profile_id: {"kind": "analyse", "revisions": {1}} if profile_id == "p1" else None
    assert transcode.validate_profile_refs(settings, lookup) == {
        "renditions": "Rendition 1: Profil passt nicht zum Baustein",
    }


def test_validate_settings_reports_specified_errors(tmp_path):
    assert transcode.validate_settings({"renditions": [], "name_pattern": "", "encoder": "GPU"}) == {
        "renditions": "1 bis 8 Renditions",
        "target": "Ordner fehlt",
        "name_pattern": "Dateiname fehlt",
        "encoder": "Ungültige Auswahl",
    }
    base = _settings(tmp_path)
    base["renditions"] = [{"id": "BAD", "name": " ", "profile": "missing"}]
    assert transcode.validate_settings(base) == {
        "renditions": "Rendition 1: Kennung ungültig",
    }
    base = _settings(tmp_path)
    base["renditions"] = [
        {"id": "r_one", "name": "Proxy", "profile": {"id": "p10", "revision": 1}},
        {"id": "r_two", "name": "proxy", "profile": {"id": "p5", "revision": 1}},
    ]
    assert transcode.validate_settings(base) == {"renditions": "Rendition 2: Name doppelt: proxy"}
    base["renditions"] = [{"id": "r_one", "name": "Proxy", "profile": "missing"}]
    assert transcode.validate_settings(base) == {"renditions": "Rendition 1: Profil fehlt"}
    base["renditions"] = [{"id": "r_one", "name": "Proxy", "profile": None}]
    assert transcode.validate_settings(base) == {"renditions": "Rendition 1: Profil fehlt"}
    base["renditions"] = [{"id": "r_one", "name": "Proxy", "profile": {"id": "p10", "revision": 1}}]
    base["name_pattern"] = "bad/name"
    assert transcode.validate_settings(base) == {"name_pattern": "Ungültiges Zeichen: /"}



def _set_nested(values, key, value):
    parts = key.split(".")
    target = values
    for part in parts[:-1]:
        target = target[part]
    target[parts[-1]] = value


@pytest.mark.parametrize("key", ["video.bitrate", "video.maxrate", "video.bufsize", "audio.bitrate"])
def test_validate_profile_rejects_invalid_bitrate_values(key):
    values = _profile_values()
    _set_nested(values, key, "10 MB")
    assert transcode.validate_profile("transcode", values) == {key: "Ungültige Bitrate"}


@pytest.mark.parametrize("frame", ["1921x1080", "1x1080", "8194x1080", "1920-by-1080"])
def test_validate_profile_rejects_invalid_frame_sizes(frame):
    values = _profile_values()
    values["video"]["frame"] = frame
    assert transcode.validate_profile("transcode", values) == {"video.frame": "Ungültige Bildgröße"}


def test_validate_profile_checks_field_types_and_required_values():
    values = _profile_values()
    values["container"] = "mkv"
    assert transcode.validate_profile("transcode", values) == {"container": "Ungültige Auswahl"}
    values = _profile_values()
    values["audio"]["sample_rate"] = 0
    assert transcode.validate_profile("transcode", values) == {"audio.sample_rate": "Zahl erwartet"}
    values = _profile_values()
    values["faststart"] = "true"
    assert transcode.validate_profile("transcode", values) == {"faststart": "Ungültige Auswahl"}
    values = _profile_values()
    values["video"]["frame"] = ""
    assert transcode.validate_profile("transcode", values) == {"video.frame": "Pflichtwert fehlt"}


def test_run_creates_all_proxy_assets_in_one_pass(tmp_path, monkeypatch):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()

    job = _job(source, _settings(target_dir), tools_dir)

    result = transcode.run(job)

    assert result.output == "original"
    assert result.asset_path is None
    assert result.log == ("Transcode fertig (CPU): 3 Renditions",)
    assert len(marker.read_text().splitlines()) == 1
    assert [asset.output for asset in result.spawned] == ["r_10", "r_5", "r_1_5"]
    assert [asset.metadata for asset in result.spawned] == [
        {"rendition": "10 Mbit"}, {"rendition": "5 Mbit"}, {"rendition": "1.5 Mbit VBR"},
    ]
    assert all(Path(asset.path).read_bytes() == b"encoded" for asset in result.spawned)
    assert all(asset.log == (f"Rendition {row['name']} (Proxy {row['name']}) aus {source}",)
               for asset, row in zip(result.spawned, _settings(target_dir)["renditions"]))
    assert not list(target_dir.glob("*.part"))
    assert source.exists()


def test_run_reports_ffmpeg_progress_across_renditions(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFMPEG_PROGRESS", "1")
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()
    reports = []

    result = transcode.run(_job(source, _settings(target_dir), tools_dir, on_progress=lambda *args: reports.append(args)))

    assert result.output == "original"
    assert len(result.spawned) == 3
    assert reports == [(0.5, 24.0, "fps", 2.0), (1.0, 30.0, "fps", 0.0)]


def test_ffmpeg_progress_reports_rate_without_known_duration(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFMPEG_PROGRESS", "1")
    source = _source(tmp_path)
    reports = []
    job = _job(source, _settings(tmp_path), tools_dir, on_progress=lambda *args: reports.append(args))

    transcode._run_ffmpeg(job, [str(tools_dir / "ffmpeg")], duration_s=None)

    assert reports == [(0.0, 24.0, "fps", None), (0.0, 30.0, "fps", None)]


def test_run_returns_error_when_job_profiles_are_missing(tmp_path, monkeypatch):
    source = _source(tmp_path)
    settings = _settings(tmp_path)
    job = ModuleJob(str(source), settings, threading.Event())

    result = transcode.run(job)

    assert result.output == "error"
    assert result.log == ("Profil fehlt im Job: p10",)


def test_existing_target_returns_error_without_running_ffmpeg(tmp_path, monkeypatch):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()
    target = target_dir / "master_10 Mbit.mp4"
    target.write_bytes(b"keep")

    result = transcode.run(_job(source, _settings(target_dir), tools_dir))

    assert result.output == "error"
    assert result.log == (f"Datei existiert bereits: {target}",)
    assert not marker.exists()
    assert target.read_bytes() == b"keep"


def test_missing_source_returns_error_without_tool_access(tmp_path):
    tools_dir = tmp_path / "unused-tools"
    result = transcode.run(_job(tmp_path / "missing.mov", _settings(tmp_path), tools_dir))

    assert result.output == "error"
    assert result.log == (f"Quelldatei nicht gefunden: {tmp_path / 'missing.mov'}",)


def test_ffprobe_failure_is_rejected_with_last_stderr_line(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFPROBE_MODE", "error")
    source = _source(tmp_path)

    result = transcode.run(_job(source, _settings(tmp_path), tools_dir))

    assert result.output == "rejected"
    assert result.log == ("Abgelehnt: Datei nicht lesbar: last probe line",)


def test_missing_video_is_rejected(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFPROBE_MODE", "no_video")
    source = _source(tmp_path)

    result = transcode.run(_job(source, _settings(tmp_path), tools_dir))

    assert result.output == "rejected"
    assert result.log == ("Abgelehnt: Kein Videobild",)


@pytest.mark.parametrize(("mode", "error_type", "message"), [
    ("temporary", RetryableError, "Transcode fehlgeschlagen: temporary failure"),
    ("permanent", RuntimeError, "Transcode fehlgeschlagen: unknown encoder: bad"),
])
def test_ffmpeg_errors_remove_partial_files(tmp_path, monkeypatch, mode, error_type, message):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFMPEG_MODE", mode)
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()

    with pytest.raises(error_type, match=message):
        transcode.run(_job(source, _settings(target_dir), tools_dir))

    assert not list(target_dir.iterdir())


def test_nvenc_permanent_failure_retries_once_with_cpu(tmp_path, monkeypatch):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_NVENC_FAIL", "1")
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()

    result = transcode.run(_job(source, _settings(target_dir, encoder="Automatisch"), tools_dir))

    assert result.output == "original"
    assert result.log == (
        "NVENC nicht nutzbar, weiter mit CPU: No NVENC capable devices found",
        "Transcode fertig (CPU): 3 Renditions",
    )
    assert len(marker.read_text().splitlines()) == 1
    assert len(result.spawned) == 3
    assert not list(target_dir.glob("*.part"))


def test_hung_ffmpeg_is_killed_and_retryable(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFMPEG_MODE", "hang")
    monkeypatch.setattr(transcode, "stall_timeout_s", 0.15)
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()

    with pytest.raises(RetryableError, match="ffmpeg reagiert nicht mehr"):
        transcode.run(_job(source, _settings(target_dir), tools_dir))

    pid = int((tmp_path / "ffmpeg.pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not list(target_dir.iterdir())


def test_stop_during_ffmpeg_terminates_process_and_cleans_parts(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFMPEG_MODE", "hang")
    monkeypatch.setattr(transcode, "stall_timeout_s", 600)
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(transcode.run, _job(source, _settings(target_dir), tools_dir, stop))
        deadline = time.monotonic() + 1
        while not (tmp_path / "ffmpeg.pid").exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert (tmp_path / "ffmpeg.pid").exists()
        pid = int((tmp_path / "ffmpeg.pid").read_text())
        started = time.monotonic()
        stop.set()
        with pytest.raises(JobStopped):
            future.result(timeout=2)
        assert time.monotonic() - started < 2

    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not list(target_dir.iterdir())


def test_real_ffmpeg_transcodes_short_lavfi_source(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg nicht installiert")
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        pytest.skip("ffprobe nicht installiert")

    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    (tools_dir / "ffmpeg").symlink_to(ffmpeg)
    (tools_dir / "ffprobe").symlink_to(ffprobe)
    source = tmp_path / "lavfi.mp4"
    subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=25:d=2", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(source)],
        check=True, timeout=30,
    )
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()
    settings = _settings(target_dir)
    settings["renditions"] = [settings["renditions"][0]]

    result = transcode.run(_job(source, settings, tools_dir))

    assert result.output == "original"
    assert len(result.spawned) == 1
    assert Path(result.spawned[0].path).is_file()
    assert not list(target_dir.glob("*.part"))


class _UnkillableProcess:
    def __init__(self):
        self.unbounded_wait = threading.Event()
        self.kill_calls = 0

    def poll(self):
        return None

    def terminate(self):
        pass

    def kill(self):
        self.kill_calls += 1

    def wait(self, timeout=None):
        if timeout is None:
            self.unbounded_wait.set()
            threading.Event().wait()
        raise subprocess.TimeoutExpired("stubborn-process", timeout)


def test_stop_process_returns_when_kill_does_not_finish():
    process = _UnkillableProcess()
    thread = threading.Thread(
        target=transcode._stop_process,
        args=(process,),
        kwargs={"graceful": True},
        daemon=True,
    )

    thread.start()
    thread.join(timeout=15)

    assert not thread.is_alive(), "process cleanup waited without a deadline"
    assert process.kill_calls == 2
    assert not process.unbounded_wait.is_set()
