"""Bounded ffprobe and ffmpeg access for QC checks."""

# IMPORTS
from collections.abc import Callable, Iterator, Mapping, Sequence
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
from threading import Event, Thread
import time
from typing import Any, BinaryIO

from marathon.modules._job import JobStopped, ModuleJob, RetryableError, ToolMissing, check_stop


# CONFIG
probe_timeout_s = 60.0
stall_timeout_s = 600.0
poll_interval_s = 0.5


# EXCEPTIONS
class ProbeFailure(Exception):
    """ffprobe completed but could not read the media file."""


class MediaDecodeError(Exception):
    """ffmpeg failed while decoding PCM."""


# FUNC
def _tool_path(root: Path, executable: str) -> Path:
    """Find an auxiliary executable in a tool folder or its bin subfolder."""
    for directory in (root, root / "bin"):
        for name in (f"{executable}.exe", executable):
            candidate = directory / name
            if candidate.is_file():
                return candidate
    raise ToolMissing(f"Zusatzprogramm fehlt: {executable}")


def _last_line(data: bytes) -> str:
    lines = [line.strip() for line in data.decode("utf-8", errors="replace").splitlines() if line.strip()]
    return lines[-1] if lines else "ohne Meldung"


def _positive_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def _stop_process(process: subprocess.Popen[bytes], graceful: bool) -> None:
    """Stop and reap a subprocess with a bounded graceful-to-forced escalation."""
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
    try:
        process.kill()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Unterprozess konnte nicht beendet werden") from error


def _probe(job: ModuleJob, executable: Path, source: Path) -> Mapping[str, Any]:
    """Read ffprobe JSON with a 60-second deadline and stop checks every 0.5 seconds."""
    command = [str(executable), "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(source)]
    check_stop(job.stop)
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
    except OSError as error:
        raise RetryableError(f"ffprobe fehlgeschlagen: {error}") from error
    deadline = time.monotonic() + probe_timeout_s
    try:
        while True:
            if job.stop.is_set():
                _stop_process(process, graceful=True)
                check_stop(job.stop)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _stop_process(process, graceful=False)
                raise RetryableError("ffprobe antwortet nicht")
            try:
                stdout, stderr = process.communicate(timeout=min(poll_interval_s, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode != 0:
            raise ProbeFailure(_last_line(stderr))
        try:
            data = json.loads(stdout)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise ProbeFailure("ffprobe-Ausgabe ungültig") from error
        if not isinstance(data, Mapping) or not isinstance(data.get("streams", ()), list):
            raise ProbeFailure("ffprobe-Ausgabe ungültig")
        return data
    finally:
        if process.poll() is None:
            _stop_process(process, graceful=False)
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()


class MediaAccess:
    """Probe one media file and decode selected audio streams into float32 PCM."""

    def __init__(
        self,
        job: ModuleJob,
        ffmpeg_dir: Path,
        file: Path,
        progress: Callable[[float], None] | None = None,
    ) -> None:
        self.job = job
        self.ffmpeg_dir = Path(ffmpeg_dir)
        self.file = Path(file)
        self._progress = progress
        ffprobe = _tool_path(self.ffmpeg_dir, "ffprobe")
        self.ffmpeg = _tool_path(self.ffmpeg_dir, "ffmpeg")
        self.probe = _probe(job, ffprobe, self.file)
        self.duration = self._duration(self.probe)
        self._active_process: subprocess.Popen[bytes] | None = None
        self._active_stdout: BinaryIO | None = None
        self._active_stderr: BinaryIO | None = None
        self._active_stop: Event | None = None
        self._active_reader: Thread | None = None

    @staticmethod
    def _duration(probe: Mapping[str, Any]) -> float | None:
        """Return the format duration, or the longest readable stream duration."""
        format_data = probe.get("format")
        duration = _positive_float(format_data.get("duration")) if isinstance(format_data, Mapping) else None
        if duration is not None:
            return duration
        return max(
            (value for stream in probe.get("streams", ()) if isinstance(stream, Mapping)
             if (value := _positive_float(stream.get("duration"))) is not None),
            default=None,
        )

    def report_progress(self, fraction: float) -> None:
        """Report a bounded fraction of the current check's decoded duration."""
        if self._progress is not None:
            self._progress(min(1.0, max(0.0, float(fraction))))

    def _audio_slot(self, stream_index: int) -> tuple[int, int]:
        audio = []
        for stream in self.probe.get("streams", ()):
            if not isinstance(stream, Mapping) or stream.get("codec_type") != "audio":
                continue
            disposition = stream.get("disposition")
            if isinstance(disposition, Mapping) and disposition.get("attached_pic"):
                continue
            try:
                index = int(stream.get("index", -1))
            except (TypeError, ValueError, OverflowError):
                continue
            audio.append(index)
        indices = audio
        if stream_index not in indices:
            raise ValueError(f"Audiostream {stream_index} nicht gefunden.")
        return indices.index(stream_index), max(1, len(indices))

    def _update_decoded_progress(self, stream_index: int, decoded_s: float) -> None:
        if self.duration is None:
            return
        slot, count = self._audio_slot(stream_index)
        self.report_progress((slot + min(1.0, decoded_s / self.duration)) / count)

    def read_pcm(
        self,
        stream_index: int,
        sample_rate: int = 48000,
        chunk_s: float = 1.0,
    ) -> Iterator[bytes]:
        """Yield interleaved little-endian float32 PCM in bounded chunks."""
        check_stop(self.job.stop)
        if sample_rate < 1 or chunk_s <= 0:
            raise ValueError("Samplerate und Chunkdauer müssen positiv sein.")
        if self._active_process is not None:
            raise RuntimeError("Es läuft bereits ein QC-Dekodiervorgang.")
        stream = None
        for row in self.probe.get("streams", ()):
            if not isinstance(row, Mapping):
                continue
            try:
                index = int(row.get("index", -1))
            except (TypeError, ValueError, OverflowError):
                continue
            if index == stream_index:
                stream = row
                break
        try:
            channels = int(stream.get("channels") or 0) if stream is not None else 0
        except (TypeError, ValueError, OverflowError):
            channels = 0
        if channels < 1:
            raise ValueError(f"Audiostream {stream_index}: Kanalzahl nicht lesbar.")
        frame_bytes = channels * 4
        chunk_bytes = max(frame_bytes, int(sample_rate * chunk_s) * frame_bytes)
        command = [
            str(self.ffmpeg), "-v", "error", "-i", str(self.file), "-map", f"0:{stream_index}",
            "-ac", str(channels), "-ar", str(sample_rate), "-c:a", "pcm_f32le", "-f", "f32le", "pipe:1",
        ]
        stderr_file = tempfile.TemporaryFile()
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=stderr_file,
                bufsize=0,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
            )
        except OSError as error:
            stderr_file.close()
            raise MediaDecodeError(str(error)) from error
        if process.stdout is None:
            stderr_file.close()
            _stop_process(process, graceful=False)
            raise MediaDecodeError("ffmpeg-Ausgabepipe fehlt")
        messages: queue.Queue[tuple[str, bytes | BaseException | None]] = queue.Queue(maxsize=4)
        stop_reader = Event()
        self._active_process = process
        self._active_stdout = process.stdout
        self._active_stderr = stderr_file
        self._active_stop = stop_reader
        last_data = [time.monotonic()]

        def publish(message: tuple[str, bytes | BaseException | None]) -> bool:
            while not stop_reader.is_set():
                try:
                    messages.put(message, timeout=0.1)
                    return True
                except queue.Full:
                    continue
            return False

        def read_pipe() -> None:
            try:
                while not stop_reader.is_set():
                    chunk = process.stdout.read(chunk_bytes)
                    if not chunk:
                        publish(("eof", None))
                        return
                    last_data[0] = time.monotonic()
                    if not publish(("data", chunk)):
                        return
            except (OSError, ValueError) as error:
                publish(("error", error))

        reader = Thread(target=read_pipe, name="marathon-qc-pcm-reader", daemon=True)
        self._active_reader = reader
        reader.start()
        decoded_s = 0.0
        pending = bytearray()
        complete = False
        try:
            while True:
                if self.job.stop.is_set():
                    self._stop_active(graceful=True)
                    check_stop(self.job.stop)
                try:
                    kind, payload = messages.get(timeout=poll_interval_s)
                except queue.Empty:
                    if time.monotonic() - last_data[0] >= stall_timeout_s:
                        self._stop_active(graceful=False)
                        raise RetryableError("ffmpeg reagiert nicht mehr")
                    continue
                if kind == "error":
                    raise MediaDecodeError(str(payload))
                if kind == "eof":
                    break
                if not isinstance(payload, bytes):
                    continue
                pending.extend(payload)
                while len(pending) >= chunk_bytes:
                    chunk = bytes(pending[:chunk_bytes])
                    del pending[:chunk_bytes]
                    if len(chunk) % frame_bytes:
                        raise MediaDecodeError("ffmpeg lieferte unvollständige PCM-Frames")
                    decoded_s += len(chunk) / frame_bytes / sample_rate
                    self._update_decoded_progress(stream_index, decoded_s)
                    yield chunk
            if pending:
                if len(pending) % frame_bytes:
                    raise MediaDecodeError("ffmpeg lieferte unvollständige PCM-Frames")
                decoded_s += len(pending) / frame_bytes / sample_rate
                self._update_decoded_progress(stream_index, decoded_s)
                yield bytes(pending)
            while process.poll() is None:
                if self.job.stop.is_set():
                    self._stop_active(graceful=True)
                    check_stop(self.job.stop)
                if time.monotonic() - last_data[0] >= stall_timeout_s:
                    self._stop_active(graceful=False)
                    raise RetryableError("ffmpeg reagiert nicht mehr")
                try:
                    process.wait(timeout=poll_interval_s)
                except subprocess.TimeoutExpired:
                    continue
            if process.returncode != 0:
                stderr_file.seek(0)
                raise MediaDecodeError(_last_line(stderr_file.read()))
            if self.duration is not None:
                self._update_decoded_progress(stream_index, self.duration)
            complete = True
        finally:
            self._finish_active(process, reader, stop_reader, stderr_file, graceful=not complete)

    def _stop_active(self, graceful: bool) -> None:
        process = self._active_process
        if process is not None and process.poll() is None:
            _stop_process(process, graceful=graceful)

    def _finish_active(
        self,
        process: subprocess.Popen[bytes],
        reader: Thread,
        stop_reader: Event,
        stderr_file: BinaryIO,
        *,
        graceful: bool,
    ) -> None:
        stop_reader.set()
        reader_alive = False
        try:
            if process.poll() is None:
                _stop_process(process, graceful=graceful)
        finally:
            if self._active_stdout is not None:
                try:
                    self._active_stdout.close()
                except OSError:
                    pass
            reader.join(timeout=5)
            reader_alive = reader.is_alive()
            stderr_file.close()
            self._active_process = None
            self._active_stdout = None
            self._active_stderr = None
            self._active_stop = None
            self._active_reader = None
        if reader_alive:
            raise RuntimeError("QC-Pipe-Leser konnte nicht beendet werden")

    def close(self) -> None:
        """Stop any still-active decoder and release its pipe, thread, and temporary stderr file."""
        process, reader, stop_reader, stderr_file = (
            self._active_process, self._active_reader, self._active_stop, self._active_stderr,
        )
        if process is None or reader is None or stop_reader is None or stderr_file is None:
            return
        self._finish_active(process, reader, stop_reader, stderr_file, graceful=False)
