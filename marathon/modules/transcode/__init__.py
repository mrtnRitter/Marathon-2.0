"""Create one proxy asset per rendition with a single ffmpeg pass."""

# IMPORTS
from collections.abc import Mapping, Sequence
import json
import math
import os
from pathlib import Path
import queue
import re
import subprocess
import tempfile
from threading import Lock, Thread
import time
from typing import Any

from marathon.common.path_ref import parse_path_ref, validate_path_ref
from marathon.modules._job import JobStopped, ModuleJob, ModuleResult, RetryableError, SpawnedAsset, ToolMissing, check_stop
from marathon.modules._pattern import PatternError, check_name_text, has_pattern, render_pattern, static_base, validate_pattern
from marathon.modules.transcode.plan import (
    Rejected, analyse, build_command, check_profile, error_tail, is_permanent_error, nvenc_probe_command,
)


# CONFIG
stall_timeout_s = 600
probe_timeout_s = 60
nvenc_timeout_s = 30
default_renditions = [{"id": "r_proxy", "name": "Proxy", "profile": None}]

defaults = {
    "renditions": default_renditions,
    "target": "",
    "name_pattern": "{name}_{rendition}",
    "encoder": "Automatisch",
}
_FIXED_OUTPUTS = {"original", "rejected", "error"}
_RENDITION_ID = re.compile(r"[a-z0-9_]{1,40}\Z")
_nvenc_cache: dict[str, bool] = {}
_nvenc_cache_lock = Lock()

MODULE = {
    "execution": "worker",
    "id": "transcode",
    "name": "Transcode",
    "category": "Medien",
    "icon": "film",
    "description": "Rechnet aus dem Master in einem Lauf alle Renditions. Jeder Proxy läuft als neues Asset über den Ausgang seiner Rendition, der Master über „Original“.",
    "has_input": True,
    "outputs": [
        {"id": "original", "label": "Original", "description": "Der Master läuft weiter"},
        {"id": "rejected", "label": "Abgelehnt", "description": "Master nicht verarbeitbar", "fail_unconnected": True},
        {"id": "error", "label": "Fehler", "description": "Transcode nach allen Versuchen fehlgeschlagen"},
    ],
    "outputs_from": {
        "setting": "renditions",
        "label_key": "name",
        "description": "Proxy dieser Rendition läuft als neues Asset weiter",
    },
    "settings": [
        {
            "key": "renditions",
            "label": "Renditions",
            "type": "rows",
            "row_id": True,
            "add_label": "Rendition hinzufügen",
            "default": default_renditions,
            "help": "Je Rendition ein Ausgang; alle entstehen in einem Lauf",
            "columns": [
                {"key": "name", "label": "Name", "type": "text"},
                {"key": "profile", "label": "Profil", "type": "profile", "profile_kind": "transcode"},
            ],
        },
        {
            "key": "target",
            "label": "Ausgabeordner",
            "type": "path",
            "default": "",
            "help": "Hierhin schreibt Transcode die Proxys",
        },
        {
            "key": "name_pattern",
            "label": "Dateiname",
            "type": "text",
            "default": "{name}_{rendition}",
            "help": "Ohne Endung; {rendition} = Name der Rendition",
        },
        {
            "key": "encoder",
            "label": "Encoder",
            "type": "select",
            "options": ["Automatisch", "CPU"],
            "default": "Automatisch",
            "help": "Automatisch nutzt NVENC, wenn der Worker es kann",
        },
    ],
    "sort_order": 70,
    "profiles": [{
        "kind": "transcode", "label": "Transcode-Profil", "fields": [
            {"key": "container", "label": "Container", "type": "select", "options": ["mp4"], "default": "mp4", "required": True},
            {"key": "faststart", "label": "Faststart", "type": "bool", "default": True, "required": True},
            {"key": "video.bitrate", "label": "Video-Bitrate", "type": "text", "default": "10M", "required": True},
            {"key": "video.maxrate", "label": "maxrate", "type": "text", "default": "10.5M", "required": True},
            {"key": "video.bufsize", "label": "bufsize", "type": "text", "default": "20M", "required": True},
            {"key": "video.frame", "label": "Bildgröße", "type": "text", "default": "1920x1080", "required": True},
            {"key": "video.profile", "label": "H.264-Profil", "type": "select", "options": ["high"], "default": "high", "required": True},
            {"key": "video.pix_fmt", "label": "Pixelformat", "type": "select", "options": ["yuv420p"], "default": "yuv420p", "required": True},
            {"key": "video.color", "label": "Farbraum", "type": "select", "options": ["bt709"], "default": "bt709", "required": True},
            {"key": "video.x264_preset", "label": "x264-Preset", "type": "select",
             "options": ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"],
             "default": "medium", "required": True},
            {"key": "nvenc.preset", "label": "NVENC-Preset", "type": "select",
             "options": ["p1", "p2", "p3", "p4", "p5", "p6", "p7"], "default": "p5", "required": True},
            {"key": "nvenc.tune", "label": "NVENC-Tune", "type": "select",
             "options": ["hq", "ll", "ull"], "default": "hq", "required": True},
            {"key": "nvenc.rc", "label": "NVENC-Ratensteuerung", "type": "select",
             "options": ["vbr", "cbr"], "default": "vbr", "required": True},
            {"key": "audio.codec", "label": "Ton-Codec", "type": "select", "options": ["aac"], "default": "aac", "required": True},
            {"key": "audio.bitrate", "label": "Ton-Bitrate", "type": "text", "default": "320k", "required": True},
            {"key": "audio.sample_rate", "label": "Abtastrate", "type": "number", "default": 48000, "required": True},
            {"key": "audio.layout", "label": "Kanäle", "type": "select", "options": ["stereo"], "default": "stereo", "required": True},
        ],
    }],
}


# EXCEPTIONS
class _ProcessFailure(Exception):
    """An ffmpeg process exited with a non-zero status."""


class _ProcessStalled(Exception):
    """An ffmpeg process stopped reporting progress."""


# FUNC
_profile_bitrate_pattern = re.compile(r"^[0-9]+(\.[0-9]+)?[kM]?$")
_profile_frame_pattern = re.compile(r"^([0-9]+)x([0-9]+)$")


def _profile_value(values: Mapping[str, Any], key: str) -> tuple[bool, Any]:
    current: Any = values
    for part in key.split("."):
        if not isinstance(current, Mapping) or part not in current:
            return False, None
        current = current[part]
    return True, current


def _profile_field_error(field: Mapping[str, Any], present: bool, value: Any) -> str | None:
    key = field["key"]
    if field.get("required") and (not present or value is None or value == ""):
        return "Pflichtwert fehlt"
    if not present or value is None or value == "":
        return None
    field_type = field["type"]
    if field_type == "select" and value not in field.get("options", []):
        return "Ungültige Auswahl"
    if field_type == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "Zahl erwartet"
        try:
            if not math.isfinite(float(value)) or value <= 0:
                return "Zahl erwartet"
        except (OverflowError, ValueError):
            return "Zahl erwartet"
    if field_type == "bool" and not isinstance(value, bool):
        return "Ungültige Auswahl"
    if key in {"video.bitrate", "video.maxrate", "video.bufsize", "audio.bitrate"}:
        if not isinstance(value, str) or _profile_bitrate_pattern.fullmatch(value) is None:
            return "Ungültige Bitrate"
    if key == "video.frame":
        match = _profile_frame_pattern.fullmatch(value) if isinstance(value, str) else None
        if match is None:
            return "Ungültige Bildgröße"
        width, height = map(int, match.groups())
        if not (2 <= width <= 8192 and 2 <= height <= 8192 and width % 2 == 0 and height % 2 == 0):
            return "Ungültige Bildgröße"
    return None


def validate_profile(kind: str, values: Mapping[str, Any]) -> dict[str, str]:
    """Validate transcode profile values and return field-specific messages."""
    if kind != "transcode":
        return {"": f"Unbekannte Profilart: {kind}"}
    if not isinstance(values, Mapping):
        return {"": "Pflichtwert fehlt"}
    fields = MODULE["profiles"][0]["fields"]
    for field in fields:
        present, value = _profile_value(values, field["key"])
        message = _profile_field_error(field, present, value)
        if message is not None:
            return {field["key"]: message}
    try:
        check_profile(values, kind)
    except ValueError as error:
        message = str(error).removeprefix(f"Profil {kind}: ")
        if message.startswith(("Eintrag unbekannt:", "Pflichtwert fehlt:")):
            key = message.split(": ", 1)[1]
            return {key: message if message.startswith("Eintrag unbekannt:") else "Pflichtwert fehlt"}
        return {"": message}
    return {}

def validate_profile_refs(
    settings: Mapping[str, Any], lookup: Any,
) -> dict[str, str]:
    """Validate referenced transcode profiles and their revisions."""
    renditions = settings.get("renditions", defaults["renditions"])
    for index, rendition in enumerate(renditions, 1):
        ref = rendition.get("profile")
        if ref is None:
            continue
        profile = lookup(ref["id"])
        if profile is None or ref["revision"] not in profile.get("revisions", set()):
            return {"renditions": f"Rendition {index}: Profil unbekannt"}
        if profile.get("kind") != "transcode":
            return {"renditions": f"Rendition {index}: Profil passt nicht zum Baustein"}
    return {}


def prepare_job_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Validate settings and copy them after checking the server-supplied profile snapshot."""
    errors = validate_settings(settings)
    if errors:
        labels = {"renditions": "Renditions", "target": "Ausgabeordner", "name_pattern": "Dateiname", "encoder": "Encoder"}
        key = next(iter(errors))
        raise ValueError(f"{labels.get(key, key)}: {errors[key]}")
    profiles = settings.get("_profiles")
    for rendition in settings.get("renditions", defaults["renditions"]):
        ref = rendition["profile"]
        if ref is not None and (not isinstance(profiles, Mapping) or ref["id"] not in profiles):
            raise ValueError(f"Profil fehlt: {ref['id']}")
    return dict(settings)


def validate_settings(settings: Mapping[str, Any]) -> dict[str, str]:
    """Validate transcode settings and return field-specific error messages."""
    errors: dict[str, str] = {}
    renditions = settings.get("renditions", defaults["renditions"])
    if not isinstance(renditions, list) or not 1 <= len(renditions) <= 8:
        errors["renditions"] = "1 bis 8 Renditions"
    else:
        names: set[str] = set()
        for index, rendition in enumerate(renditions, 1):
            if not isinstance(rendition, Mapping):
                errors["renditions"] = f"Rendition {index}: Kennung ungültig"
                break
            rendition_id = rendition.get("id")
            if (
                not isinstance(rendition_id, str)
                or _RENDITION_ID.fullmatch(rendition_id) is None
                or rendition_id in _FIXED_OUTPUTS
                or any(row.get("id") == rendition_id for row in renditions[:index - 1] if isinstance(row, Mapping))
            ):
                errors["renditions"] = f"Rendition {index}: Kennung ungültig"
                break
            name = rendition.get("name")
            if not isinstance(name, str) or not name.strip():
                errors["renditions"] = f"Rendition {index}: Name fehlt"
                break
            normalized_name = name.casefold()
            if normalized_name in names:
                errors["renditions"] = f"Rendition {index}: Name doppelt: {name}"
                break
            names.add(normalized_name)
            profile = rendition.get("profile")
            if (not isinstance(profile, Mapping) or not isinstance(profile.get("id"), str) or not profile["id"]
                    or not isinstance(profile.get("revision"), int) or isinstance(profile.get("revision"), bool)
                    or profile["revision"] < 1):
                errors["renditions"] = f"Rendition {index}: Profil fehlt"
                break

    target = settings.get("target", defaults["target"])
    target_error = validate_path_ref(target)
    if target_error:
        errors["target"] = target_error
    else:
        pattern_error = validate_pattern(parse_path_ref(target).path)
        if pattern_error:
            errors["target"] = pattern_error

    name_pattern = settings.get("name_pattern", defaults["name_pattern"])
    if not isinstance(name_pattern, str):
        errors["name_pattern"] = "Text erwartet"
    elif not name_pattern:
        errors["name_pattern"] = "Dateiname fehlt"
    else:
        pattern_error = validate_pattern(name_pattern)
        if pattern_error:
            errors["name_pattern"] = pattern_error
        else:
            name_error = check_name_text(name_pattern)
            if name_error:
                errors["name_pattern"] = name_error

    if settings.get("encoder", defaults["encoder"]) not in ("Automatisch", "CPU"):
        errors["encoder"] = "Ungültige Auswahl"
    return errors


def _tool_path(root: Path, executable: str) -> Path:
    names = (f"{executable}.exe", executable)
    for directory in (root, root / "bin"):
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    raise ToolMissing("Zusatzprogramm fehlt: ffmpeg")


def _stderr_text(handle: Any) -> str:
    handle.seek(0)
    return handle.read().decode("utf-8", errors="replace")


def _stop_process(process: subprocess.Popen, *, graceful: bool) -> None:
    if process.poll() is not None:
        return
    try:
        process.terminate() if graceful else process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
        return
    except subprocess.TimeoutExpired:
        pass
    for _ in range(2):
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait(timeout=5)
            return
        except subprocess.TimeoutExpired:
            continue


def _capture_process(
    job: ModuleJob,
    command: Sequence[str],
    timeout_s: float,
    timeout_message: str,
    *,
    timeout_is_error: bool,
) -> tuple[int, bytes, bytes] | None:
    check_stop(job.stop)
    process = subprocess.Popen(
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
    )
    deadline = time.monotonic() + timeout_s
    try:
        while True:
            if job.stop.is_set():
                _stop_process(process, graceful=True)
                check_stop(job.stop)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _stop_process(process, graceful=False)
                if timeout_is_error:
                    raise RetryableError(timeout_message)
                return None
            try:
                stdout, stderr = process.communicate(timeout=min(0.5, remaining))
                return process.returncode, stdout, stderr
            except subprocess.TimeoutExpired:
                continue
    finally:
        if process.poll() is None:
            _stop_process(process, graceful=False)


def _probe_media(job: ModuleJob, ffprobe: Path, source: Path) -> Mapping[str, Any] | ModuleResult:
    command = [
        str(ffprobe), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(source),
    ]
    try:
        result = _capture_process(job, command, probe_timeout_s, "ffprobe antwortet nicht", timeout_is_error=True)
    except OSError as error:
        raise RetryableError(f"ffprobe fehlgeschlagen: {error}") from error
    if result is None:
        raise RetryableError("ffprobe antwortet nicht")
    return_code, stdout, stderr = result
    if return_code != 0:
        lines = [line.strip() for line in stderr.decode("utf-8", errors="replace").splitlines() if line.strip()]
        last_line = lines[-1] if lines else "ohne Meldung"
        return ModuleResult(output="rejected", log=(f"Abgelehnt: Datei nicht lesbar: {last_line}",))
    try:
        return json.loads(stdout)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return ModuleResult(output="rejected", log=("Abgelehnt: Datei nicht lesbar: ffprobe-Ausgabe ungültig",))


def _probe_nvenc(job: ModuleJob, ffmpeg: Path, profile: Mapping[str, Any]) -> bool:
    try:
        result = _capture_process(
            job,
            nvenc_probe_command(str(ffmpeg), profile),
            nvenc_timeout_s,
            "NVENC-Prüfung überschritten",
            timeout_is_error=False,
        )
    except (OSError, RetryableError):
        return False
    return result is not None and result[0] == 0


def _nvenc_available(job: ModuleJob, ffmpeg: Path, profile: Mapping[str, Any]) -> bool:
    key = str(ffmpeg.resolve())
    while not _nvenc_cache_lock.acquire(timeout=0.5):
        check_stop(job.stop)
    try:
        if key not in _nvenc_cache:
            _nvenc_cache[key] = _probe_nvenc(job, ffmpeg, profile)
        return _nvenc_cache[key]
    finally:
        _nvenc_cache_lock.release()


def _run_ffmpeg(job: ModuleJob, command: Sequence[str], duration_s: float | None) -> None:
    try:
        stderr_file = tempfile.TemporaryFile()
        ffmpeg_command = list(command)
        if "-progress" not in ffmpeg_command:
            input_index = ffmpeg_command.index("-i") if "-i" in ffmpeg_command else 1
            ffmpeg_command[input_index:input_index] = ["-progress", "pipe:1", "-nostats"]
        process = subprocess.Popen(
            ffmpeg_command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=stderr_file,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
    except OSError as error:
        raise RetryableError(f"Transcode fehlgeschlagen: {error}") from error

    progress: queue.Queue[tuple[float, bytes]] = queue.Queue()

    def read_progress() -> None:
        try:
            if process.stdout is None:
                return
            for line in iter(process.stdout.readline, b""):
                progress.put((time.monotonic(), line))
        except (OSError, ValueError):
            return

    reader = Thread(target=read_progress, name="marathon-transcode-progress", daemon=True)
    reader.start()
    last_progress = time.monotonic()
    duration_us = round(duration_s * 1_000_000) if duration_s is not None and duration_s > 0 else None
    progress_block: dict[str, str] = {}
    failure: Exception | None = None
    try:
        while True:
            check_stop(job.stop)
            while True:
                try:
                    progress_time, line = progress.get_nowait()
                    last_progress = progress_time
                    key, separator, value = line.decode("utf-8", errors="replace").strip().partition("=")
                    if not separator:
                        continue
                    progress_block[key] = value
                    if key != "progress":
                        continue
                    try:
                        out_time_us = max(0, int(progress_block.get("out_time_us", "0")))
                    except (ValueError, OverflowError):
                        out_time_us = 0
                    try:
                        fps = float(progress_block["fps"])
                        if not math.isfinite(fps):
                            fps = None
                    except (KeyError, ValueError, OverflowError):
                        fps = None
                    try:
                        speed = float(progress_block.get("speed", "").removesuffix("x"))
                        if not math.isfinite(speed):
                            speed = None
                    except (ValueError, OverflowError):
                        speed = None
                    done = min(1.0, out_time_us / duration_us) if duration_us else 0.0
                    eta_s = max(0.0, (duration_us - out_time_us) / 1_000_000 / speed) if duration_us and speed and speed > 0 else None
                    job.report_progress(done, fps, "fps" if fps is not None else None, eta_s)
                    progress_block.clear()
                except queue.Empty:
                    break
            return_code = process.poll()
            if return_code is not None:
                break
            if time.monotonic() - last_progress >= stall_timeout_s:
                _stop_process(process, graceful=False)
                failure = _ProcessStalled("ffmpeg reagiert nicht mehr")
                break
            try:
                process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                continue
        reader.join(timeout=5)
        if reader.is_alive():
            if process.stdout is not None:
                process.stdout.close()
            reader.join(timeout=1)
            if reader.is_alive():
                raise RuntimeError("Fortschrittsleser konnte nicht beendet werden")
        if failure is not None:
            raise failure
        if process.returncode != 0:
            raise _ProcessFailure(error_tail(_stderr_text(stderr_file)))
    except JobStopped:
        _stop_process(process, graceful=True)
        raise
    finally:
        if process.poll() is None:
            _stop_process(process, graceful=False)
        if process.stdout is not None:
            process.stdout.close()
        stderr_file.close()
        reader.join(timeout=5)


def _remove_files(paths: Sequence[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


def _target_directory(
    target_pattern: str, job: ModuleJob
) -> Path | ModuleResult:
    if not has_pattern(target_pattern):
        target_dir = Path(target_pattern)
        if not target_dir.is_dir():
            return ModuleResult(output="error", log=(f"Zielordner nicht gefunden: {target_dir}",))
        return target_dir

    base = Path(static_base(target_pattern))
    if not base.is_dir():
        return ModuleResult(output="error", log=(f"Zielordner nicht gefunden: {base}",))
    try:
        target_dir = Path(render_pattern(target_pattern, job.metadata, job.asset_path))
        target_dir.resolve().relative_to(base.resolve())
        target_dir.mkdir(parents=True, exist_ok=True)
    except PatternError as error:
        return ModuleResult(output="error", log=(str(error),))
    except (OSError, ValueError) as error:
        return ModuleResult(output="error", log=(f"Zielordner nicht verfügbar: {error}",))
    return target_dir


def _file_targets(
    target_dir: Path, settings: Mapping[str, Any], job: ModuleJob
) -> tuple[list[tuple[Mapping[str, Any], Path, Mapping[str, Any]]], ModuleResult | None]:
    renditions = settings.get("renditions", defaults["renditions"])
    name_pattern = settings.get("name_pattern", defaults["name_pattern"])
    targets: list[tuple[Mapping[str, Any], Path, Mapping[str, Any]]] = []
    names: set[str] = set()
    profiles = settings.get("_profiles")
    for rendition in renditions:
        try:
            name = render_pattern(name_pattern, job.metadata, job.asset_path, extra={"rendition": rendition["name"]})
        except PatternError as error:
            return [], ModuleResult(output="error", log=(str(error),))
        if not name or name in {".", ".."}:
            return [], ModuleResult(output="error", log=(f"Ungültiger Dateiname: {name}",))
        if name.casefold() in names:
            return [], ModuleResult(output="error", log=(f"Dateiname doppelt: {name}",))
        names.add(name.casefold())
        target = target_dir / f"{name}.mp4"
        if target.exists():
            return [], ModuleResult(output="error", log=(f"Datei existiert bereits: {target}",))
        profile_ref = rendition["profile"]
        profile_id = profile_ref["id"]
        if not isinstance(profiles, Mapping) or profile_id not in profiles:
            return [], ModuleResult(output="error", log=(f"Profil fehlt im Job: {profile_id}",))
        targets.append((rendition, target, profiles[profile_id]))
    return targets, None


def _transcode_error(message: str, encoder: str) -> None:
    if encoder == "nvenc" and is_permanent_error(message):
        raise _ProcessFailure(message)
    if is_permanent_error(message):
        raise RuntimeError(f"Transcode fehlgeschlagen: {message}")
    raise RetryableError(f"Transcode fehlgeschlagen: {message}")


def run(job: ModuleJob) -> ModuleResult:
    """Transcode one master into all configured proxy rendition assets."""
    errors = validate_settings(job.settings)
    labels = {"renditions": "Renditions", "target": "Ausgabeordner", "name_pattern": "Dateiname", "encoder": "Encoder"}
    for key, label in labels.items():
        if key in errors:
            raise ValueError(f"{label}: {errors[key]}")

    check_stop(job.stop)
    source = Path(job.asset_path)
    if not source.is_file():
        return ModuleResult(output="error", log=(f"Quelldatei nicht gefunden: {source}",))

    target_ref = parse_path_ref(job.settings.get("target", defaults["target"]))
    target_dir = _target_directory(target_ref.path, job)
    if isinstance(target_dir, ModuleResult):
        return target_dir
    targets, target_error = _file_targets(target_dir, job.settings, job)
    if target_error is not None:
        return target_error

    tool_root = job.tool("ffmpeg")
    ffmpeg = _tool_path(Path(tool_root), "ffmpeg")
    ffprobe = _tool_path(Path(tool_root), "ffprobe")
    probe = _probe_media(job, ffprobe, source)
    if isinstance(probe, ModuleResult):
        return probe
    try:
        media = analyse(probe)
    except Rejected as error:
        return ModuleResult(output="rejected", log=(f"Abgelehnt: {error}",))

    encoder_name = job.settings.get("encoder", defaults["encoder"])
    encoder = "cpu" if encoder_name == "CPU" else "nvenc" if _nvenc_available(job, ffmpeg, targets[0][2]["values"]) else "cpu"
    fallback_log: tuple[str, ...] = ()
    part_paths = [Path(f"{target}.part") for _, target, _ in targets]
    renamed: list[Path] = []
    try:
        while True:
            command = build_command(
                str(ffmpeg), str(source), media,
                [(str(part), profile["values"]) for part, (_, _, profile) in zip(part_paths, targets)],
                encoder,
            )
            try:
                _run_ffmpeg(job, command, media.duration)
                break
            except _ProcessStalled as error:
                raise RetryableError(str(error)) from error
            except _ProcessFailure as error:
                _remove_files(part_paths)
                if encoder == "nvenc" and is_permanent_error(str(error)):
                    fallback_log = (f"NVENC nicht nutzbar, weiter mit CPU: {error}",)
                    encoder = "cpu"
                    continue
                _transcode_error(str(error), encoder)

        for part, (_, target, _) in zip(part_paths, targets):
            if target.exists():
                _remove_files((*part_paths, *renamed))
                return ModuleResult(output="error", log=(f"Datei existiert bereits: {target}",))
            if not part.is_file():
                raise RuntimeError(f"Transcode fehlgeschlagen: Teil-Datei fehlt: {part}")
            os.replace(part, target)
            renamed.append(target)
    except BaseException:
        _remove_files((*part_paths, *renamed))
        raise
    finally:
        _remove_files(part_paths)

    spawned = tuple(
        SpawnedAsset(
            path=str(target),
            output=rendition["id"],
            log=(f"Rendition {rendition['name']} ({profile['name']}) aus {source}",),
            metadata={"rendition": rendition["name"]},
        )
        for rendition, target, profile in targets
    )
    encoder_label = "NVENC" if encoder == "nvenc" else "CPU"
    return ModuleResult(
        output="original",
        log=fallback_log + (f"Transcode fertig ({encoder_label}): {len(spawned)} Renditions",),
        spawned=spawned,
    )


# MAIN

# EXEC
