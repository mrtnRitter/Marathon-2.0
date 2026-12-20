"""Tests for the worker-side transcode module."""

# IMPORTS
from concurrent.futures import Future, ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import time

import pytest

import marathon.modules.transcode as transcode
from marathon.modules import load_catalog, profile_refs
from marathon.modules._job import JobStopped, ModuleJob, RetryableError
from marathon.modules.copy import validate_settings as validate_copy_settings


# FUNC
def test_transcode_has_only_original_and_error_as_fixed_outputs():
    assert [output["id"] for output in transcode.MODULE["outputs"]] == ["original", "error"]


def test_encoder_setting_has_no_help() -> None:
    encoder = next(setting for setting in transcode.MODULE["settings"] if setting["key"] == "encoder")
    assert "help" not in encoder


def _profile_values(bitrate="10", maxrate="10.5", bufsize="20"):
    values = _form_values()
    values["video"].update(bitrate=bitrate, maxrate=maxrate, bufsize=bufsize, width=320, height=180)
    return values


def _path_ref(folder: Path) -> dict:
    return {"location": "local", "worker_id": "wrk_1", "path": str(folder)}


def _settings(target_dir: Path, *, encoder: str = "CPU") -> dict:
    settings = {
        "renditions": [
            {"id": "r_10", "name": "10 Mbit", "profile": {"id": "p10", "revision": 1}},
            {"id": "r_5", "name": "5 Mbit", "profile": {"id": "p5", "revision": 1}},
            {"id": "r_1_5", "name": "1.5 Mbit VBR", "profile": {"id": "p15", "revision": 1}},
        ],
        "encoder": encoder,
    }

    for row in settings["renditions"]:
        row.update(target=_path_ref(target_dir), name_pattern="{name}_{ausgang}")
    return settings


def _job(
    source: Path, settings: dict, tools_dir: Path, stop: threading.Event | None = None, on_progress=None
) -> ModuleJob:
    job_settings = dict(settings)
    job_settings.setdefault("_profiles", {
        "p10": {"name": "Proxy 10 Mbit", "revision": 1, "values": _profile_values()},
        "p5": {"name": "Proxy 5 Mbit", "revision": 1, "values": _profile_values("5", "5.25", "10")},
        "p15": {"name": "Proxy 1.5 Mbit VBR", "revision": 1, "values": _profile_values("1.5", "3", "3")},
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
        "if mode == 'invalid': print('not JSON'); raise SystemExit(0)\n"
        "if mode == 'null': print('null'); raise SystemExit(0)\n"
        "data = {'streams': [{'codec_type': 'video', 'width': 1280, 'height': 720, 'sample_aspect_ratio': '1:1', 'duration': '2'}], 'format': {'duration': '2'}}\n"
        "if mode == 'no_video': data['streams'] = [{'codec_type': 'audio', 'channels': 2, 'channel_layout': 'stereo'}]\n"
        "if mode == 'empty': data['streams'] = []\n"
        "if mode == 'opposite': data['streams'][0]['field_order'] = 'bb'\n"
        "print(json.dumps(data))\n",
        encoding="utf-8",
    )
    ffmpeg = tools_dir / "ffmpeg"
    ffmpeg.write_text(
        f"#!{sys.executable}\n"
        "import os, pathlib, subprocess, sys, time\n"
        "args = sys.argv[1:]\n"
        "probe = '-frames:v' in args and 'h264_nvenc' in args\n"
        "if probe:\n"
        "    raise SystemExit(0)\n"
        "if os.environ.get('FAKE_NVENC_FAIL') == '1' and 'h264_nvenc' in args: print('No NVENC capable devices found', file=sys.stderr); raise SystemExit(1)\n"        "with open(os.environ['FAKE_FFMPEG_MARKER'], 'a', encoding='utf-8') as marker: marker.write('run\\n')\n"
        "if error := os.environ.get('FAKE_NVENC_STDERR'):\n"
        "    codecs = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == '-c:v']\n"
        "    with open(os.environ['FAKE_FFMPEG_MARKER'] + '.codecs', 'a') as handle: handle.write(','.join(codecs) + '\\n')\n"
        "    if any(codec.endswith('_nvenc') for codec in codecs): print(error, file=sys.stderr); raise SystemExit(1)\n"
        "pathlib.Path(os.environ['FAKE_FFMPEG_PID']).write_text(str(os.getpid()))\n"
        "parts = [pathlib.Path(arg) for arg in args if arg.endswith('.part')]\n"
        "for part in parts: part.write_bytes(b'partial')\n"
        "mode = os.environ.get('FAKE_FFMPEG_MODE', 'success')\n"
        "if mode == 'hang':\n"
        "    while True: time.sleep(0.05)\n"
        "if mode == 'temporary': print('temporary failure', file=sys.stderr); raise SystemExit(1)\n"
        "if mode == 'permanent': print('unknown encoder: bad', file=sys.stderr); raise SystemExit(1)\n"
        "if mode == 'one_output': print(f'[out#1/wav] invalid {parts[1]}', file=sys.stderr); raise SystemExit(1)\n"
        "if mode == 'many_outputs': print(f'[out#1/wav] invalid {parts[0]}', file=sys.stderr); raise SystemExit(1)\n"
        "if target := os.environ.get('FAKE_LATE_TARGET'):\n"
        "    with open(target, 'xb') as handle: handle.write(b'keep')\n"
        "for part in parts: part.write_bytes(b'encoded')\n"
        "if mode == 'inherited_pipe':\n"
        "    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        "    pathlib.Path(os.environ['FAKE_FFMPEG_PID'] + '.child').write_text(str(child.pid))\n"
        "if release := os.environ.get('FAKE_PROGRESS_RELEASE'):\n"
        "    print('out_time_us=1000000\\nfps=24.0\\nspeed=0.50x\\nprogress=continue', flush=True)\n"
        "    deadline = time.monotonic() + 12\n"
        "    while not pathlib.Path(release).exists() and time.monotonic() < deadline: time.sleep(0.01)\n"
        "print('progress=end', flush=True) if not os.environ.get('FAKE_PROGRESS_RELEASE') else None\n",
        encoding="utf-8",
    )
    ffprobe.chmod(0o755)
    ffmpeg.chmod(0o755)
    return tools_dir, marker


def _source(tmp_path: Path) -> Path:
    source = tmp_path / "master.mov"
    source.write_bytes(b"master")
    return source



def _background(call):
    result = Future()

    def run_call():
        try:
            result.set_result(call())
        except BaseException as error:
            result.set_exception(error)

    thread = threading.Thread(target=run_call, daemon=True)
    thread.start()
    return thread, result


def _observe_progress(monkeypatch, release):
    monkeypatch.setenv("FAKE_PROGRESS_RELEASE", str(release))
    reports = []

    def report(*args):
        reports.append(args)
        release.touch()

    return report, reports


# TESTS
def test_prepare_job_settings_includes_profile_values():
    settings = {
        "renditions": [{"id": "r_one", "name": "One", "profile": {"id": "p5", "revision": 1},
                        "target": _path_ref(Path("/tmp/proxies")), "name_pattern": "{name}_{ausgang}"}],
        "encoder": "CPU",
        "_profiles": {"p5": {"name": "Proxy", "revision": 1, "values": _profile_values("5", "5.25", "10")}},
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
        "description": "Datei dieses Ausgangs läuft als neues Asset weiter",
    }
    rendition_setting = next(item for item in transcode.MODULE["settings"] if item["key"] == "renditions")
    assert rendition_setting["type"] == "rows"
    assert rendition_setting["row_id"] is True
    assert rendition_setting["add_label"] == "Ausgang hinzufügen"
    assert rendition_setting["layout"] == "blocks"
    assert rendition_setting["required"] and rendition_setting["default"] == []
    columns = rendition_setting["columns"]
    assert [col["key"] for col in columns] == ["name", "profile", "target", "name_pattern"]
    assert all(col["required"] for col in columns)
    assert columns[1]["profile_kind"] == "transcode"
    for column in columns[2:]:
        assert column["pattern"] and column["placeholders"] == ["name", "profil", "ausgang"]
    assert columns[3]["default"] == "{name}_{ausgang}"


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
        "renditions": "Ausgang 1: Profil unbekannt",
    }
    lookup = lambda profile_id: {"kind": "analyse", "revisions": {1}} if profile_id == "p1" else None
    assert transcode.validate_profile_refs(settings, lookup) == {
        "renditions": "Ausgang 1: Profil passt nicht zum Baustein",
    }


def test_validate_settings_reports_specified_errors(tmp_path):
    assert transcode.validate_settings({"renditions": [], "encoder": "GPU"}) == {
        "renditions": "1 bis 8 Ausgänge", "encoder": "Ungültige Auswahl",
    }
    base = _settings(tmp_path)
    row, other, _ = base["renditions"]
    for fields, message in [
        ({"id": "BAD"}, "Kennung ungültig"), ({"name": " "}, "Name fehlt"),
        ({"profile": "missing"}, "Profil fehlt"), ({"profile": None}, "Profil fehlt"),
        ({"target": ""}, "Ordner fehlt"), ({"name_pattern": ""}, "Dateiname fehlt"),
        ({"name_pattern": "bad/name"}, "Ungültiges Zeichen: /"),
    ]:
        assert transcode.validate_settings({"renditions": [row | fields]}) == {"renditions": f"Ausgang 1: {message}"}
    names = [row | {"name": "Proxy"}, other | {"name": "proxy"}]
    assert transcode.validate_settings({"renditions": names}) == {"renditions": "Ausgang 2: Name doppelt: proxy"}


def test_target_cells_use_the_same_path_validation_as_top_level_settings(tmp_path):
    row = _settings(tmp_path)["renditions"][0]
    for target in (_path_ref(tmp_path), r"\\server\share", str(tmp_path), "relative"):
        top_level_error = validate_copy_settings({"target": target}).get("target")
        errors = transcode.validate_settings({"renditions": [row | {"target": target}]})
        assert errors == ({"renditions": f"Ausgang 1: {top_level_error}"} if top_level_error else {})


def test_validate_settings_allows_only_empty_required_values_for_presets():
    assert transcode.validate_settings({"renditions": []}, allow_empty=True) == {}
    assert transcode.validate_settings({"renditions": None}, allow_empty=True) == {}
    row = {"id": "a", "name": "", "profile": None, "target": None, "name_pattern": []}
    assert transcode.validate_settings({"renditions": [row]}, allow_empty=True) == {}
    row["name_pattern"] = "bad/name"
    assert transcode.validate_settings({"renditions": [row]}, allow_empty=True) == {
        "renditions": "Ausgang 1: Ungültiges Zeichen: /",
    }


def _form_values():
    values = {}
    for field in transcode.MODULE["profiles"][0]["fields"]:
        if "default" not in field:
            continue
        *parents, key = field["key"].split(".")
        target = values
        for part in parents:
            target = target.setdefault(part, {})
        target[key] = field["default"]
    return values


@pytest.mark.parametrize("key", ["video.bitrate", "video.maxrate", "video.bufsize", "audio.bitrate"])
def test_validate_profile_rejects_invalid_bitrate_values(key):
    values = _form_values()
    section, name = key.split(".")
    values[section][name] = "10 MB"
    assert transcode.validate_profile("transcode", values) == {key: "Zahl oder auto" if key == "video.bufsize" else "Ungültige Bitrate"}


@pytest.mark.parametrize(("height", "message"), [
    (1081, "Ungültige Bildgröße"), (1, "Ungültige Bildgröße"), (8194, "Ungültige Bildgröße"),
    ("1080", "Ungültige Zahl"),
])
def test_validate_profile_rejects_invalid_frame_sizes(height, message):
    values = _form_values()
    values["video"]["height"] = height
    assert transcode.validate_profile("transcode", values) == {"video.height": message}


def test_validate_profile_checks_field_types_and_required_values():
    values = _form_values()
    values["container"] = "mkv"
    assert transcode.validate_profile("transcode", values) == {"container": "Ungültige Auswahl"}
    values = _form_values()
    values["audio"]["sample_rate"] = 0
    assert transcode.validate_profile("transcode", values) == {"audio.sample_rate": "Ungültige Auswahl"}
    values = _form_values()
    values["faststart"] = "true"
    assert transcode.validate_profile("transcode", values) == {}
    values = _form_values()
    values["video"]["bitrate"] = ""
    assert transcode.validate_profile("transcode", values) == {"video.bitrate": "Pflichtfeld"}


def test_run_creates_all_proxy_assets_in_one_pass(tmp_path, monkeypatch):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()

    settings = _settings(target_dir)
    settings["renditions"][0]["target"] = str(target_dir)
    job = _job(source, settings, tools_dir)

    result = transcode.run(job)

    assert result.output == "original"
    assert result.asset_path is None
    assert result.log == ("Transcode fertig: 3 Ausgänge",)
    assert len(marker.read_text().splitlines()) == 1
    assert [asset.output for asset in result.spawned] == ["r_10", "r_5", "r_1_5"]
    assert [asset.metadata for asset in result.spawned] == [
        {"ausgang": row["name"], "profil": f"Proxy {row['name']}"} for row in job.settings["renditions"]
    ]
    assert all(Path(asset.path).read_bytes() == b"encoded" for asset in result.spawned)
    assert all(asset.log == (f"Ausgang {row['name']} (Profil Proxy {row['name']}, CPU) aus {source}",)
               for asset, row in zip(result.spawned, _settings(target_dir)["renditions"]))
    assert not list(target_dir.glob("*.part"))
    assert source.exists()


def test_run_reports_ffmpeg_progress_across_renditions(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    report, reports = _observe_progress(monkeypatch, tmp_path / "release")
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()
    result = transcode.run(_job(source, _settings(target_dir), tools_dir, on_progress=report))

    assert result.output == "original"
    assert len(result.spawned) == 3
    assert reports == [(0.5, 24.0, "fps", 2.0)]


def test_ffmpeg_progress_reports_rate_without_known_duration(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    report, reports = _observe_progress(monkeypatch, tmp_path / "release")
    source = _source(tmp_path)
    job = _job(source, _settings(tmp_path), tools_dir, on_progress=report)

    transcode._run_ffmpeg(job, [str(tools_dir / "ffmpeg")], duration_s=None)

    assert reports == [(0.0, 24.0, "fps", None)]


def test_run_returns_error_when_job_profiles_are_missing(tmp_path, monkeypatch):
    source = _source(tmp_path)
    settings = _settings(tmp_path)
    job = ModuleJob(str(source), settings, threading.Event())

    result = transcode.run(job)

    assert result.output == "error"
    assert result.log == ("Profil fehlt im Job: p10",)


@pytest.mark.parametrize("late", [False, True])
def test_existing_target_gets_first_free_suffix(tmp_path, monkeypatch, late):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    source = _source(tmp_path)
    target_dir = tmp_path / "proxies"
    target_dir.mkdir()
    target = target_dir / "master_10 Mbit.mp4"
    if late:
        monkeypatch.setenv("FAKE_LATE_TARGET", str(target))
    else:
        target.write_bytes(b"keep")

    result = transcode.run(_job(source, _settings(target_dir), tools_dir))

    assert result.output == "original"
    assert marker.read_text().splitlines() == ["run"]
    assert Path(result.spawned[0].path).name == "master_10 Mbit_1.mp4"
    assert target.read_bytes() == b"keep"


def test_same_run_names_are_casefolded(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    settings = _settings(tmp_path)
    for row, name in zip(settings["renditions"], ["Clip", "clip", "Other"]):
        row["name_pattern"] = name
    result = transcode.run(_job(_source(tmp_path), settings, tools_dir))
    assert [Path(asset.path).name for asset in result.spawned] == ["Clip.mp4", "clip_1.mp4", "Other.mp4"]


def test_late_replace_failure_rolls_back_all_outputs(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    folder = tmp_path / "out"
    folder.mkdir()
    keep = folder / "master_10 Mbit.mp4"
    keep.write_bytes(b"keep")
    replace = os.replace

    def fail_second(part, target):
        if target.name == "master_5 Mbit.mp4":
            assert target.is_file()
            raise PermissionError("replace failed")
        replace(part, target)

    monkeypatch.setattr(transcode.os, "replace", fail_second)
    with pytest.raises(OSError, match="replace failed"):
        transcode.run(_job(_source(tmp_path), _settings(folder), tools_dir))
    assert list(folder.iterdir()) == [keep]
    assert keep.read_bytes() == b"keep"



def test_review_reservation_replaced_by_foreign_file_uses_next_name(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    folder = tmp_path / "out"
    folder.mkdir()
    target = folder / "master_10 Mbit.mp4"
    open_file, close_file = os.open, os.close
    reservation_fd = None

    def track_open(path, flags, *args, **kwargs):
        nonlocal reservation_fd
        fd = open_file(path, flags, *args, **kwargs)
        if path == target and flags & os.O_EXCL:
            reservation_fd = fd
        return fd

    def replace_after_close(fd):
        nonlocal reservation_fd
        close_file(fd)
        if fd == reservation_fd:
            reservation_fd = None
            target.unlink()
            target.write_bytes(b"fremd")

    monkeypatch.setattr(transcode.os, "open", track_open)
    monkeypatch.setattr(transcode.os, "close", replace_after_close)
    result = transcode.run(_job(_source(tmp_path), _settings(folder), tools_dir))
    assert target.read_bytes() == b"fremd"
    assert Path(result.spawned[0].path) == folder / "master_10 Mbit_1.mp4"
    assert not list(folder.glob("*.part"))


def test_review_rollback_keeps_foreign_replacement(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    folder = tmp_path / "out"
    folder.mkdir()
    first = folder / "master_10 Mbit.mp4"
    replace = os.replace

    def fail_second(part, target):
        if target.name == "master_5 Mbit.mp4":
            first.unlink()
            first.write_bytes(b"fremd")
            raise PermissionError("replace failed")
        replace(part, target)

    monkeypatch.setattr(transcode.os, "replace", fail_second)
    with pytest.raises(PermissionError, match="replace failed"):
        transcode.run(_job(_source(tmp_path), _settings(folder), tools_dir))
    assert first.read_bytes() == b"fremd"
    assert list(folder.iterdir()) == [first]


def test_missing_source_returns_error_without_tool_access(tmp_path):
    tools_dir = tmp_path / "unused-tools"
    result = transcode.run(_job(tmp_path / "missing.mov", _settings(tmp_path), tools_dir))

    assert result.output == "error"
    assert result.log == (f"Quelldatei nicht gefunden: {tmp_path / 'missing.mov'}",)


@pytest.mark.parametrize(("mode", "reason"), [
    ("error", "Datei nicht lesbar: last probe line"),
    ("invalid", "Datei nicht lesbar: ffprobe-Ausgabe ungültig"),
    ("null", "Datei nicht lesbar: ffprobe-Ausgabe ungültig"),
])
def test_unreadable_source_returns_error(tmp_path, monkeypatch, mode, reason):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFPROBE_MODE", mode)
    source = _source(tmp_path)

    result = transcode.run(_job(source, _settings(tmp_path), tools_dir))

    assert result.output == "error"
    assert result.log == (f"Nicht verarbeitbar: {reason}",)
    assert not marker.exists()


def test_missing_video_and_audio_returns_error(tmp_path, monkeypatch):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFPROBE_MODE", "empty")
    source = _source(tmp_path)

    result = transcode.run(_job(source, _settings(tmp_path), tools_dir))

    assert result.output == "error"
    assert result.log == ("Nicht verarbeitbar: Weder Bild noch Ton",)
    assert not marker.exists()



def test_plan_error_skips_encoding(tmp_path, monkeypatch):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFPROBE_MODE", "opposite")
    job = _job(_source(tmp_path), _settings(tmp_path), tools_dir)
    job.settings["_profiles"]["p10"]["values"]["video"]["scan"] = "Interlaced oberes zuerst"
    result = transcode.run(job)
    assert result.output == "error"
    assert result.log == ("Halbbild-Reihenfolge der Quelle passt nicht zum Profil Proxy 10 Mbit",)
    assert not marker.exists()
    assert not list(tmp_path.glob("*.part"))


@pytest.mark.parametrize(("mode", "error_type", "message"), [
    ("temporary", RetryableError, "Transcode fehlgeschlagen: temporary failure"),
    ("permanent", RuntimeError, "Transcode fehlgeschlagen: unknown encoder: bad"),
    ("one_output", RetryableError, r"Ausgang 5 Mbit \(Profil Proxy 5 Mbit\) fehlgeschlagen:"),
    ("many_outputs", RetryableError, "Transcode fehlgeschlagen:"),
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
        "Transcode fertig: 3 Ausgänge",
    )
    assert len(marker.read_text().splitlines()) == 1
    assert len(result.spawned) == 3
    assert not list(target_dir.glob("*.part"))




def _mixed_encoder_job(tmp_path, tools_dir):
    settings = _settings(tmp_path, encoder="Automatisch")
    settings["renditions"] = settings["renditions"][:2]
    job = _job(_source(tmp_path), settings, tools_dir)
    job.settings["_profiles"]["p5"]["values"]["video"]["bit_depth"] = "10 Bit"
    return job


def test_review_permanent_cpu_output_failure_does_not_retry(tmp_path, monkeypatch):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    error = "[out#1/mp4] unknown encoder: bad"
    monkeypatch.setenv("FAKE_NVENC_STDERR", error)
    with pytest.raises(RuntimeError) as failure:
        transcode.run(_mixed_encoder_job(tmp_path, tools_dir))
    assert str(failure.value) == f"Ausgang 5 Mbit (Profil Proxy 5 Mbit) fehlgeschlagen: {error}"
    assert marker.read_text().splitlines() == ["run"]
    assert marker.with_suffix(".txt.codecs").read_text().splitlines() == ["h264_nvenc,libx264"]


def test_review_permanent_device_error_retries_all_outputs_on_cpu(tmp_path, monkeypatch):
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    job = _mixed_encoder_job(tmp_path, tools_dir)
    codec_log = marker.with_suffix(".txt.codecs")
    cases = [("[h264_nvenc @ 0x1] No capable devices found", "[h264_nvenc @ 0x1] No capable devices found"),
             ("CUDA\na\nb\nc\nd\nunknown encoder: bad", "a | b | c | d | unknown encoder: bad")]
    for stderr, tail in cases:
        marker.unlink(missing_ok=True)
        codec_log.unlink(missing_ok=True)
        monkeypatch.setenv("FAKE_NVENC_STDERR", stderr)
        result = transcode.run(job)
        assert result.log == (f"NVENC nicht nutzbar, weiter mit CPU: {tail}", "Transcode fertig: 2 Ausgänge")
        assert marker.read_text().splitlines() == ["run", "run"]
        assert codec_log.read_text().splitlines() == ["h264_nvenc,libx264", "libx264,libx264"]


def test_nvenc_probes_are_cached_separately_per_codec_and_path(tmp_path, monkeypatch):
    probe_calls = []

    def probe(job, ffmpeg, codec):
        probe_calls.append((ffmpeg, codec))
        return codec == "h264_nvenc"

    monkeypatch.setattr(transcode, "_probe_nvenc", probe)
    monkeypatch.setattr(transcode, "_nvenc_cache", {})
    tools_dir, marker = _tools(tmp_path, monkeypatch)
    settings = _settings(tmp_path, encoder="Automatisch")
    job = _job(_source(tmp_path), settings, tools_dir)
    job.settings["_profiles"]["p5"]["values"]["video"]["codec"] = "H.265"
    result = transcode.run(job)
    assert result.output == "original"
    assert ["NVENC" in asset.log[0] for asset in result.spawned] == [True, False, True]
    assert marker.read_text().splitlines() == ["run"]
    assert probe_calls == [(tools_dir / "ffmpeg", "h264_nvenc"), (tools_dir / "ffmpeg", "hevc_nvenc")]
    assert not transcode._nvenc_available(job, tools_dir / "ffmpeg", "hevc_nvenc")
    assert transcode._nvenc_available(job, tools_dir / "other-ffmpeg", "h264_nvenc")
    assert probe_calls[-1] == (tools_dir / "other-ffmpeg", "h264_nvenc") and len(probe_calls) == 3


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
        try:
            while not list(target_dir.glob("*.part")) and time.monotonic() < deadline:
                time.sleep(0.01)
            assert list(target_dir.iterdir()) and all(path.suffix == ".part" for path in target_dir.iterdir())
        finally:
            started = time.monotonic()
            stop.set()
        with pytest.raises(JobStopped):
            future.result(timeout=2)
        assert time.monotonic() - started < 2

    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not list(target_dir.iterdir())
    assert not any(thread.name == "marathon-transcode-progress" for thread in threading.enumerate())



@pytest.mark.parametrize("stop_during_run", [True, False], ids=["stop", "success"])
def test_review_blocked_progress_does_not_delay_job(tmp_path, monkeypatch, stop_during_run):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    release = tmp_path / "release"
    monkeypatch.setenv("FAKE_PROGRESS_RELEASE", str(release))
    entered, finished, unblock = threading.Event(), threading.Event(), threading.Event()

    def report(*_args):
        entered.set()
        try:
            unblock.wait()
        finally:
            finished.set()

    job = _job(_source(tmp_path), _settings(tmp_path), tools_dir, on_progress=report)
    thread, result = _background(lambda: transcode.run(job))
    try:
        assert entered.wait(timeout=4)
        start = time.monotonic()
        if stop_during_run:
            job.stop.set()
        else:
            release.touch()
        thread.join(timeout=5)
        assert not thread.is_alive(), "completion waited for the progress callback"
        assert time.monotonic() - start <= 3
        if stop_during_run:
            with pytest.raises(JobStopped):
                result.result(timeout=0)
        else:
            assert result.result(timeout=0).output == "original"
        pid = int((tmp_path / "ffmpeg.pid").read_text())
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)
    finally:
        unblock.set()
        release.touch()
        job.stop.set()
        thread.join(timeout=3)
        if entered.is_set():
            assert finished.wait(timeout=2)

def test_review_no_progress_after_end(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    release = tmp_path / "release"
    monkeypatch.setenv("FAKE_PROGRESS_RELEASE", str(release))
    calculating, unblock = threading.Event(), threading.Event()
    reports = []
    reporters = []
    isfinite = transcode.math.isfinite

    def delay_progress_calculation(value):
        thread = threading.current_thread()
        if thread.name == "marathon-transcode-report" and not calculating.is_set():
            reporters.append(thread)
            calculating.set()
            unblock.wait()
        return isfinite(value)

    monkeypatch.setattr(transcode.math, "isfinite", delay_progress_calculation)
    job = _job(_source(tmp_path), _settings(tmp_path), tools_dir, on_progress=lambda *args: reports.append(args))
    thread, result = _background(lambda: transcode.run(job))
    try:
        assert calculating.wait(timeout=4)
        release.touch()
        thread.join(timeout=5)
        assert not thread.is_alive()
        assert result.result(timeout=0).output == "original"
    finally:
        unblock.set()
        release.touch()
        thread.join(timeout=3)
        for reporter in reporters:
            reporter.join(timeout=3)
    assert not reporters[0].is_alive()
    assert reports == []



def test_review_success_does_not_wait_for_inherited_progress_pipe(tmp_path, monkeypatch):
    tools_dir, _ = _tools(tmp_path, monkeypatch)
    monkeypatch.setenv("FAKE_FFMPEG_MODE", "inherited_pipe")
    job = _job(_source(tmp_path), _settings(tmp_path), tools_dir)
    child_pid = tmp_path / "ffmpeg.pid.child"
    start = time.monotonic()
    thread, result = _background(lambda: transcode.run(job))
    try:
        thread.join(timeout=5)
        assert not thread.is_alive(), "completion waited for progress pipe EOF"
        assert time.monotonic() - start <= 3
        assert child_pid.is_file()
        assert result.result(timeout=0).output == "original"
    finally:
        job.stop.set()
        if child_pid.exists():
            try:
                os.kill(int(child_pid.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass
        thread.join(timeout=3)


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
    audio_dir = tmp_path / "Audio"
    audio_dir.mkdir()
    settings["renditions"] = settings["renditions"][:2]
    settings["renditions"][1].update(target=_path_ref(tmp_path / "{ausgang}"), name="Audio",
                                    name_pattern="{name}_{profil}")
    job = _job(source, settings, tools_dir)
    wav = job.settings["_profiles"]["p5"]["values"]
    wav.update(container="WAV", video={"enabled": False})
    wav["audio"]["codec"] = "PCM"

    result = transcode.run(job)

    assert result.output == "original"
    assert len(result.spawned) == 2
    mp4, audio = (Path(asset.path) for asset in result.spawned)
    assert mp4 == target_dir / "lavfi_10 Mbit.mp4"
    assert audio == audio_dir / "lavfi_Proxy 5 Mbit.wav"
    for path, codec in [(mp4, "h264"), (audio, "pcm_s24le")]:
        probe = subprocess.run([ffprobe, "-v", "error", "-show_streams", str(path)],
                               check=True, timeout=10, capture_output=True, text=True)
        assert f"codec_name={codec}" in probe.stdout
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
