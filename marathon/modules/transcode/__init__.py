"""Create one asset per output with a single FFmpeg pass."""

# IMPORTS
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
from threading import Event, Lock, Thread
import time
from typing import Any
from uuid import uuid4

from marathon.common.path_ref import parse_path_ref, validate_path, validate_path_ref
from marathon.modules._job import JobStopped, ModuleJob, ModuleResult, RetryableError, SpawnedAsset, ToolMissing, check_stop
from marathon.modules._pattern import PatternError, check_name_text, has_pattern, pattern_keys, render_pattern, static_base, validate_pattern
from marathon.modules.transcode.plan import (
    NotProcessable, analyse, build_command, error_tail, is_permanent_error, nvenc_probe_command,
)
from marathon.modules.transcode.plan_video import PlanError, nvenc_codec
from marathon.modules.transcode.profile_spec import PROFILE_FIELDS, validate_transcode_profile


# CONFIG
stall_timeout_s = 600
probe_timeout_s = 60
nvenc_timeout_s = 30
defaults: dict[str, Any] = {"renditions": [], "encoder": "Automatisch"}
_PLACEHOLDERS = ["name", "profil", "ausgang"]
_FIXED_OUTPUTS = {"original", "error"}
_RENDITION_ID = re.compile(r"[a-z0-9_]{1,40}\Z")
_nvenc_cache: dict[tuple[str, str], bool] = {}
_nvenc_cache_lock = Lock()

MODULE = {
    "execution": "worker",
    "id": "transcode",
    "name": "Transcode",
    "category": "Medien",
    "icon": "film",
    "description": "Rechnet aus der Quelle in einem Lauf alle Ausgänge. Jede Datei läuft als neues Asset über ihren Ausgang, die Quelle über „Original“.",
    "has_input": True,
    "outputs": [
        {"id": "original", "label": "Original", "description": "Der Master läuft weiter"},
        {"id": "error", "label": "Fehler", "description": "Quelle nicht verarbeitbar oder Transcode fehlgeschlagen"},
    ],
    "outputs_from": {
        "setting": "renditions",
        "label_key": "name",
        "description": "Datei dieses Ausgangs läuft als neues Asset weiter",
    },
    "settings": [
        {
            "key": "renditions",
            "label": "Ausgänge",
            "type": "rows",
            "row_id": True,
            "layout": "blocks",
            "max_rows": 8,
            "required": True,
            "add_label": "Ausgang hinzufügen",
            "default": defaults["renditions"],
            "help": "Je Ausgang ein Profil; alle Ausgänge entstehen in einem Lauf",
            "columns": [
                {"key": "name", "label": "Name", "type": "text", "required": True},
                {"key": "profile", "label": "Profil", "type": "profile", "profile_kind": "transcode", "required": True},
                {"key": "target", "label": "Ordner", "type": "path", "required": True,
                 "pattern": True, "placeholders": _PLACEHOLDERS},
                {"key": "name_pattern", "label": "Dateiname", "type": "text", "required": True,
                 "pattern": True, "placeholders": _PLACEHOLDERS, "default": "{name}_{ausgang}"},
            ],
        },
        {
            "key": "encoder",
            "label": "Encoder",
            "type": "select",
            "options": ["Automatisch", "CPU"],
            "default": "Automatisch",
            "help": "Automatisch nutzt NVENC, wenn Worker und Profil es können",
        },
    ],
    "sort_order": 70,
    "profiles": [{"kind": "transcode", "label": "Transcode-Profil", "fields": PROFILE_FIELDS}],
}


# EXCEPTIONS
class _ProcessFailure(Exception):
    """An ffmpeg process exited with a non-zero status."""

    def __init__(self, stderr: str) -> None:
        super().__init__(error_tail(stderr))
        self.stderr = stderr


class _ProcessStalled(Exception):
    """An ffmpeg process stopped reporting progress."""


# FUNC
def validate_profile(kind: str, values: Mapping[str, Any]) -> dict[str, str]:
    """Validate transcode profile values and return field-specific messages."""
    if kind != "transcode":
        return {"": f"Unbekannte Profilart: {kind}"}
    if not isinstance(values, Mapping):
        return {"": "Pflichtwert fehlt"}
    return validate_transcode_profile(values)


def _valid_ref(value: Any) -> bool:
    return (isinstance(value, Mapping) and isinstance(value.get("id"), str) and bool(value["id"].strip())
            and type(value.get("revision")) is int and value["revision"] > 0)


def validate_profile_refs(settings: Mapping[str, Any], lookup: Any) -> dict[str, str]:
    """Validate referenced transcode profiles and their revisions."""
    rows = settings.get("renditions")
    for index, row in enumerate(rows if isinstance(rows, list) else (), 1):
        ref = row.get("profile") if isinstance(row, Mapping) else None
        if not _valid_ref(ref):
            continue
        profile = lookup(ref["id"])
        if profile is None or ref["revision"] not in profile.get("revisions", set()):
            return {"renditions": f"Ausgang {index}: Profil unbekannt"}
        if profile.get("kind") != "transcode":
            return {"renditions": f"Ausgang {index}: Profil passt nicht zum Baustein"}
    return {}


def _check_settings(settings: Mapping[str, Any], *, worker_job: bool = False) -> None:
    errors = _settings_errors(settings, allow_empty=False, worker_job=worker_job)
    if errors:
        key, message = next(iter(errors.items()))
        labels = {"renditions": "Ausgänge", "encoder": "Encoder"}
        raise ValueError(f"{labels[key]}: {message}")


def prepare_job_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """Validate job settings and check that the server supplied every profile snapshot."""
    _check_settings(settings)
    missing = _missing_profile(settings)
    if missing is not None:
        raise ValueError(f"Profil fehlt: {missing}")
    return dict(settings)


def _missing_profile(settings: Mapping[str, Any]) -> str | None:
    profiles = settings.get("_profiles")
    for row in settings["renditions"]:
        profile_id = row["profile"]["id"]
        if not isinstance(profiles, Mapping) or profile_id not in profiles:
            return profile_id
    return None


def _empty(value: Any) -> bool:
    return value is None or value == [] or (isinstance(value, str) and not value.strip())


def _pattern_error(pattern: str) -> str | None:
    error = validate_pattern(pattern)
    if error:
        return error
    if "rendition" in pattern_keys(pattern):
        return "Muster: Wert fehlt für „rendition“"
    return None


def _rows_error(rows: Any, allow_empty: bool, worker_job: bool) -> str | None:
    if allow_empty and _empty(rows):
        return None
    if not isinstance(rows, list) or not (1 <= len(rows) <= 8):
        return f"{0 if allow_empty else 1} bis 8 Ausgänge"
    ids: set[str] = set()
    names: set[str] = set()
    for index, row in enumerate(rows, 1):
        error = _row_error(row, ids, names, allow_empty, worker_job)
        if error:
            return f"Ausgang {index}: {error}"
    return None


def _row_error(
    row: Any, ids: set[str], names: set[str], allow_empty: bool, worker_job: bool,
) -> str | None:
    row_id = row.get("id") if isinstance(row, Mapping) else None
    if not isinstance(row_id, str) or not _RENDITION_ID.fullmatch(row_id) or row_id in _FIXED_OUTPUTS | ids:
        return "Kennung ungültig"
    ids.add(row_id)
    name, profile, target, pattern = (row.get(key) for key in ("name", "profile", "target", "name_pattern"))
    if not (allow_empty and _empty(name)):
        if not isinstance(name, str) or _empty(name):
            return "Name fehlt"
        normalized = name.casefold()
        if normalized in names:
            return f"Name doppelt: {name}"
        names.add(normalized)
    if not (allow_empty and _empty(profile)) and not _valid_ref(profile):
        return "Profil fehlt"
    if not (allow_empty and (_empty(target) or isinstance(target, Mapping) and _empty(target.get("path")))):
        if _empty(target):
            return "Ordner fehlt"
        if worker_job and isinstance(target, str):
            # A translated path string no longer carries the worker selection.
            error = validate_path(parse_path_ref(target).path)
        else:
            error = validate_path_ref(target)
        error = error or _pattern_error(parse_path_ref(target).path)
        if error:
            return error
    if not (allow_empty and _empty(pattern)):
        if not isinstance(pattern, str) or _empty(pattern):
            return "Dateiname fehlt"
        return _pattern_error(pattern) or check_name_text(pattern)
    return None


def validate_settings(settings: Mapping[str, Any], *, allow_empty: bool = False) -> dict[str, str]:
    """Return settings errors; presets may leave required output fields empty."""
    return _settings_errors(settings, allow_empty=allow_empty, worker_job=False)


def _settings_errors(settings: Mapping[str, Any], *, allow_empty: bool, worker_job: bool) -> dict[str, str]:
    errors = {}
    error = _rows_error(settings.get("renditions", defaults["renditions"]), allow_empty, worker_job)
    if error:
        errors["renditions"] = error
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
        return ModuleResult(output="error", log=(f"Nicht verarbeitbar: Datei nicht lesbar: {last_line}",))
    try:
        probe = json.loads(stdout)
    except (json.JSONDecodeError, UnicodeDecodeError):
        probe = None
    if isinstance(probe, dict):
        return probe
    return ModuleResult(output="error", log=("Nicht verarbeitbar: Datei nicht lesbar: ffprobe-Ausgabe ungültig",))


def _probe_nvenc(job: ModuleJob, ffmpeg: Path, codec: str) -> bool:
    try:
        result = _capture_process(
            job,
            nvenc_probe_command(str(ffmpeg), codec),
            nvenc_timeout_s,
            "NVENC-Prüfung überschritten",
            timeout_is_error=False,
        )
    except (OSError, RetryableError):
        return False
    return result is not None and result[0] == 0


def _nvenc_available(job: ModuleJob, ffmpeg: Path, codec: str) -> bool:
    key = (str(ffmpeg.resolve()), codec)
    deadline = time.monotonic() + nvenc_timeout_s + 15
    while not _nvenc_cache_lock.acquire(timeout=0.5):
        check_stop(job.stop)
        if time.monotonic() >= deadline:
            return False
    try:
        check_stop(job.stop)
        if key not in _nvenc_cache:
            _nvenc_cache[key] = _probe_nvenc(job, ffmpeg, codec)
        return _nvenc_cache[key]
    finally:
        _nvenc_cache_lock.release()


def _run_ffmpeg(job: ModuleJob, command: Sequence[str], duration_s: float | None) -> None:
    with tempfile.TemporaryFile() as stderr_file:
        _run_process(job, command, duration_s, stderr_file)


def _run_process(job: ModuleJob, command: Sequence[str], duration_s: float | None, stderr_file: Any) -> None:
    check_stop(job.stop)
    try:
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

    try:
        _watch_process(job, process, duration_s, stderr_file)
    finally:
        if process.poll() is None:
            _stop_process(process, graceful=False)


def _report_progress(job: ModuleJob, block: Mapping[str, str], duration_us: int | None, finished: Event) -> None:
    try:
        out_time_us = max(0, int(block.get("out_time_us", "0")))
    except (ValueError, OverflowError):
        out_time_us = 0

    def finite(key: str) -> float | None:
        try:
            value = float(block.get(key, "").removesuffix("x"))
        except (ValueError, OverflowError):
            return None
        return value if math.isfinite(value) else None

    fps, speed = finite("fps"), finite("speed")
    done = min(1.0, out_time_us / duration_us) if duration_us else 0.0
    eta = max(0.0, (duration_us - out_time_us) / 1_000_000 / speed) if duration_us and speed and speed > 0 else None
    if not finished.is_set():
        job.report_progress(done, fps, "fps" if fps is not None else None, eta)


def _watch_process(job: ModuleJob, process: subprocess.Popen, duration_s: float | None, stderr_file: Any) -> None:
    pipe = process.stdout
    ready, finished = Event(), Event()
    slot_lock = Lock()
    latest: dict[str, str] | None = None
    last_progress = time.monotonic()
    duration_us = round(duration_s * 1_000_000) if duration_s is not None and duration_s > 0 else None

    def read_progress() -> None:
        nonlocal last_progress, latest
        if pipe is None:
            return
        try:
            block: dict[str, str] = {}
            for line in iter(pipe.readline, b""):
                if finished.is_set():
                    return
                last_progress = time.monotonic()
                key, separator, value = line.decode("utf-8", errors="replace").strip().partition("=")
                if separator and key in {"out_time_us", "fps", "speed"}:
                    block[key] = value
                elif separator and key == "progress":
                    with slot_lock:
                        latest = block
                        ready.set()
                    block = {}
        except (OSError, ValueError):
            pass
        finally:
            pipe.close()

    def report_latest() -> None:
        nonlocal latest
        while not finished.is_set():
            if not ready.wait(timeout=0.5):
                continue
            with slot_lock:
                block, latest = latest, None
                ready.clear()
            if finished.is_set():
                return
            if block is not None:
                try:
                    _report_progress(job, block, duration_us, finished)
                except Exception:
                    pass

    reader = None
    try:
        reader = Thread(target=read_progress, name="marathon-transcode-progress", daemon=True)
        reader.start()
        Thread(target=report_latest, name="marathon-transcode-report", daemon=True).start()
        while True:
            check_stop(job.stop)
            return_code = process.poll()
            if return_code is not None:
                if return_code != 0:
                    raise _ProcessFailure(_stderr_text(stderr_file))
                reader.join(timeout=1)
                return
            if time.monotonic() - last_progress >= stall_timeout_s:
                raise _ProcessStalled("ffmpeg reagiert nicht mehr")
            job.stop.wait(timeout=0.5)
    except JobStopped:
        _stop_process(process, graceful=True)
        raise
    finally:
        finished.set()
        ready.set()
        if pipe is not None and (reader is None or reader.ident is None):
            pipe.close()


def _remove_files(paths: Sequence[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass


@dataclass(frozen=True)
class _Output:
    row_id: str
    name: str
    profile_name: str
    values: Mapping[str, Any]
    base_target: Path
    number: int
    part: Path

    @property
    def target(self) -> Path:
        return _numbered(self.base_target, self.number)


def _target_directory(pattern: str, job: ModuleJob, extra: Mapping[str, str]) -> Path:
    target_dir = Path(render_pattern(pattern, job.metadata, job.asset_path, extra=extra))
    base = Path(static_base(pattern)) if has_pattern(pattern) else target_dir
    if not base.is_dir():
        raise PatternError(f"Zielordner nicht gefunden: {base}")
    if has_pattern(pattern):
        try:
            target_dir = target_dir.resolve()
            target_dir.relative_to(base.resolve())
            target_dir.mkdir(parents=True, exist_ok=True)
        except (OSError, ValueError) as error:
            raise PatternError(f"Zielordner nicht verfügbar: {error}") from error
    return target_dir.resolve()


def _numbered(target: Path, number: int) -> Path:
    return target.with_name(f"{target.stem}_{number}{target.suffix}") if number else target


def _file_targets(job: ModuleJob) -> list[_Output]:
    targets = []
    names: set[str] = set()
    for row in job.settings["renditions"]:
        check_stop(job.stop)
        profile = job.settings["_profiles"][row["profile"]["id"]]
        extra = {"ausgang": row["name"], "profil": profile["name"]}
        try:
            folder = _target_directory(parse_path_ref(row["target"]).path, job, extra)
            name = render_pattern(row["name_pattern"], job.metadata, job.asset_path, extra=extra)
            if not name or name in {".", ".."}:
                raise PatternError(f"Ungültiger Dateiname: {name}")
        except PatternError as error:
            raise PatternError(f"Ausgang {row['name']}: {error}") from error
        values = profile["values"]
        base = folder / f"{name}.{values['container'].lower()}"
        number = 0
        target = base
        while str(target).casefold() in names or os.path.lexists(target):
            check_stop(job.stop)
            number += 1
            target = _numbered(base, number)
        names.add(str(target).casefold())
        # Separate concurrent jobs even when they plan the same final name.
        part = folder / f".{uuid4().hex}.part"
        targets.append(_Output(row["id"], row["name"], profile["name"], values, base, number, part))
    return targets


_Fingerprint = tuple[int, int, int, int]
_OwnedFile = tuple[Path, _Fingerprint]


def _fingerprint(info: os.stat_result) -> _Fingerprint:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _still_owned(path: Path, fingerprint: _Fingerprint) -> bool:
    try:
        return _fingerprint(os.stat(path)) == fingerprint
    except FileNotFoundError:
        return False


def _remove_owned(files: Sequence[_OwnedFile]) -> None:
    for path, fingerprint in files:
        try:
            if _still_owned(path, fingerprint):
                path.unlink()
        except OSError:
            pass


def _publish(job: ModuleJob, output: _Output, owned: list[_OwnedFile], planned: set[str]) -> Path:
    if not output.part.is_file():
        raise RuntimeError(f"Transcode fehlgeschlagen: Teil-Datei fehlt: {output.part}")
    number = output.number
    while True:
        check_stop(job.stop)
        target = _numbered(output.base_target, number)
        number += 1
        if str(target).casefold() in planned:
            continue
        try:
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666)
        except FileExistsError:
            continue
        try:
            reservation = _fingerprint(os.fstat(fd))
            owned.append((target, reservation))
        finally:
            os.close(fd)
        published = _fingerprint(os.stat(output.part))
        if not _still_owned(target, reservation):
            owned.pop()
            continue
        os.replace(output.part, target)
        owned[-1] = (target, published)
        return target


def _output_error(message: str, outputs: Sequence[_Output]) -> str:
    indices = set(re.findall(r"(?<!\w)out#([0-9]+)(?!\w)", message))
    indices.update(str(index) for index, output in enumerate(outputs) if str(output.part) in message)
    if len(indices) == 1 and (index_text := next(iter(indices))) in {str(i) for i in range(len(outputs))}:
        index = int(index_text)
        output = outputs[index]
        return f"Ausgang {output.name} (Profil {output.profile_name}) fehlgeschlagen: {message}"
    return f"Transcode fehlgeschlagen: {message}"


def run(job: ModuleJob) -> ModuleResult:
    """Transcode one source to all configured outputs with one successful FFmpeg pass."""
    _check_settings(job.settings, worker_job=True)
    check_stop(job.stop)
    source = Path(job.asset_path)
    if not source.is_file():
        return ModuleResult(output="error", log=(f"Quelldatei nicht gefunden: {source}",))
    missing = _missing_profile(job.settings)
    if missing is not None:
        return ModuleResult(output="error", log=(f"Profil fehlt im Job: {missing}",))

    tool_root = job.tool("ffmpeg")
    ffmpeg = _tool_path(Path(tool_root), "ffmpeg")
    ffprobe = _tool_path(Path(tool_root), "ffprobe")
    probe = _probe_media(job, ffprobe, source)
    if isinstance(probe, ModuleResult):
        return probe
    try:
        media = analyse(probe)
    except NotProcessable as error:
        return ModuleResult(output="error", log=(f"Nicht verarbeitbar: {error}",))

    try:
        outputs = _file_targets(job)
    except PatternError as error:
        return ModuleResult(output="error", log=(str(error),))

    def command(encoders: Sequence[str]) -> list[str]:
        return build_command(str(ffmpeg), str(source), media, [
            (str(out.part), out.values, encoder, out.profile_name) for out, encoder in zip(outputs, encoders)
        ])

    cpu_encoders = ["cpu"] * len(outputs)
    try:
        cpu_command = command(cpu_encoders)
    except PlanError as error:
        return ModuleResult(output="error", log=(str(error),))
    encoders = cpu_encoders
    if job.settings.get("encoder", defaults["encoder"]) == "Automatisch":
        encoders = []
        for out in outputs:
            video = out.values.get("video", {})
            codec = nvenc_codec(video) if video.get("enabled") else None
            encoders.append("nvenc" if codec and _nvenc_available(job, ffmpeg, codec) else "cpu")

    parts = [out.part for out in outputs]
    fallback_log: tuple[str, ...] = ()
    owned: list[_OwnedFile] = []
    try:
        while True:
            use_nvenc = "nvenc" in encoders
            try:
                _run_ffmpeg(job, command(encoders) if use_nvenc else cpu_command, media.duration)
                break
            except _ProcessStalled as error:
                raise RetryableError(str(error)) from error
            except _ProcessFailure as error:
                message = str(error)
                permanent = is_permanent_error(message)
                stderr = error.stderr.casefold()
                if use_nvenc and permanent and ("nvenc" in stderr or "cuda" in stderr):
                    _remove_files(parts)
                    fallback_log = (f"NVENC nicht nutzbar, weiter mit CPU: {message}",)
                    encoders = cpu_encoders
                    continue
                error_type = RuntimeError if permanent else RetryableError
                raise error_type(_output_error(message, outputs)) from error

        planned = {str(out.target).casefold() for out in outputs}
        spawned = []
        for out, encoder in zip(outputs, encoders):
            planned.remove(str(out.target).casefold())
            target = _publish(job, out, owned, planned)
            planned.add(str(target).casefold())
            spawned.append(SpawnedAsset(
                path=str(target), output=out.row_id,
                log=(f"Ausgang {out.name} (Profil {out.profile_name}, {encoder.upper()}) aus {source}",),
                metadata={"ausgang": out.name, "profil": out.profile_name},
            ))
        check_stop(job.stop)
        return ModuleResult(output="original", log=fallback_log + (f"Transcode fertig: {len(spawned)} Ausgänge",),
                            spawned=tuple(spawned))
    except BaseException:
        _remove_owned(owned)
        raise
    finally:
        _remove_files(parts)


# MAIN

# EXEC
