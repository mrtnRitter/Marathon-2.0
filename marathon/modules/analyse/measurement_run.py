"""Run resolved media measurements and return a structured analysis result."""

# IMPORTS
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
import time
from typing import Any

from marathon.common.analysis_metadata import validate_analysis_metadata
from marathon.modules._job import JobStopped, ModuleJob, ModuleResult, RetryableError, check_stop
from marathon.modules.analyse.media import MediaAccess, MediaDecodeError, ProbeFailure
from marathon.modules.analyse.measurements import merge_measurements


# CONFIG
app_name = "Marathon"
app_version = "2.0.0"
_sections = {"audio", "video", "reference_frame"}


# FUNC
def _file_identity(path: Path) -> tuple[int, int, int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _error(message: str) -> ModuleResult:
    return ModuleResult(output="error", log=(message,))


def run_measurements(
    job: ModuleJob,
    resolved: Sequence[tuple[str, str, Mapping[str, Any], Callable]],
) -> ModuleResult:
    """Measure one unchanged asset and return its validated structured findings."""
    check_stop(job.stop)
    source = Path(job.asset_path)
    try:
        started_identity = _file_identity(source)
    except OSError as error:
        return _error(f"Datei nicht lesbar: {error}")

    count = len(resolved)
    started = time.monotonic()
    last_progress_at = float("-inf")
    current_index = 0

    def report_progress(done: float, *, force: bool = False) -> None:
        nonlocal last_progress_at
        now = time.monotonic()
        if not force and now - last_progress_at < 1:
            return
        last_progress_at = now
        rate = done / (now - started) if now > started else None
        eta_s = (1 - done) / rate if rate and rate > 0 else None
        job.report_progress(done, rate=rate, unit="x", eta_s=eta_s)

    def report_measure_progress(fraction: float) -> None:
        if count:
            report_progress((current_index + fraction) / count)

    media: MediaAccess | None = None
    try:
        check_stop(job.stop)
        try:
            media = MediaAccess(job, Path(job.tool("ffmpeg")), source, report_measure_progress)
        except ProbeFailure as error:
            return _error(f"Datei nicht lesbar: {error}")
        except MediaDecodeError as error:
            raise RetryableError(f"Messung fehlgeschlagen: {error}") from error

        findings: dict[str, Any] = {
            "source": {"size_bytes": started_identity[2], "mtime_ns": started_identity[3]},
        }
        for current_index, (tool_id, section, profile, measure) in enumerate(resolved):
            check_stop(job.stop)
            if section not in _sections:
                return _error(f"Ungültiger Messbereich: {section}")
            try:
                measurement = measure(media.probe, profile, media)
                if not isinstance(measurement, Mapping):
                    return _error(f"Messung lieferte keinen Befund: {tool_id}")
                merge_measurements(findings, section, measurement)
            except MediaDecodeError as error:
                raise RetryableError(f"Messung fehlgeschlagen: {tool_id}: {error}") from error
            except (TypeError, ValueError) as error:
                return _error(f"Ungültiger Messbefund: {tool_id}: {error}")
            report_progress((current_index + 1) / count)

        check_stop(job.stop)
        try:
            current_identity = _file_identity(source)
        except OSError as error:
            raise RetryableError(f"Datei änderte sich während der Messung: {error}") from error
        if current_identity != started_identity:
            raise RetryableError("Datei änderte sich während der Messung")

        try:
            validate_analysis_metadata(findings)
        except ValueError as error:
            return _error(str(error))
        report_progress(1.0, force=True)
        check_stop(job.stop)
        return ModuleResult(
            output="measured",
            metadata={"analysis": findings},
            log=(f"Messung abgeschlossen: {count} Messungen",),
        )
    finally:
        if media is not None:
            media.close()


# MAIN


# EXEC
