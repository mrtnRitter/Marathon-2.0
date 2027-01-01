"""Bounded ffprobe and ffmpeg access for analysis checks."""

# IMPORTS
from collections.abc import Callable, Iterator, Mapping, Sequence
import json
import os
from pathlib import Path
import queue
import re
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
    """ffmpeg failed while decoding media."""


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

    def _start_pipe(
        self,
        command: list[str],
        *,
        read_size: int,
        split_lines: bool,
    ) -> tuple[
        subprocess.Popen[bytes], BinaryIO, Thread, Event,
        queue.Queue[tuple[str, bytes | BaseException | None]], list[float],
    ]:
        """Start ffmpeg and one bounded reader thread for either byte chunks or lines."""
        if self._active_process is not None:
            raise RuntimeError("Es läuft bereits ein Analyse-Dekodiervorgang.")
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
        last_data = [time.monotonic()]
        self._active_process = process
        self._active_stdout = process.stdout
        self._active_stderr = stderr_file
        self._active_stop = stop_reader

        def publish(message: tuple[str, bytes | BaseException | None]) -> bool:
            while not stop_reader.is_set():
                try:
                    messages.put(message, timeout=0.1)
                    return True
                except queue.Full:
                    continue
            return False

        def read_pipe() -> None:
            pending = b""
            try:
                while not stop_reader.is_set():
                    chunk = process.stdout.read(read_size)
                    if not chunk:
                        break
                    last_data[0] = time.monotonic()
                    if split_lines:
                        lines = (pending + chunk).split(b"\n")
                        pending = lines.pop()
                        for line in lines:
                            if not publish(("data", line.removesuffix(b"\r"))):
                                return
                    elif not publish(("data", chunk)):
                        return
                if split_lines and pending and not stop_reader.is_set():
                    publish(("data", pending.removesuffix(b"\r")))
                publish(("eof", None))
            except (OSError, ValueError) as error:
                publish(("error", error))

        reader = Thread(target=read_pipe, name="marathon-analyse-pipe-reader", daemon=True)
        self._active_reader = reader
        reader.start()
        return process, stderr_file, reader, stop_reader, messages, last_data

    def _pipe_data(
        self,
        messages: queue.Queue[tuple[str, bytes | BaseException | None]],
        last_data: list[float],
    ) -> Iterator[bytes]:
        """Yield reader output while applying shared stop and stall checks."""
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
                return
            if isinstance(payload, bytes):
                yield payload

    def _wait_for_pipe(self, process: subprocess.Popen[bytes], stderr_file: BinaryIO,
                       last_data: list[float], stream_index: int | None) -> None:
        """Wait for ffmpeg, enforcing the same stop, stall, exit, and progress rules."""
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
        if self.duration is not None and stream_index is not None:
            self._update_decoded_progress(stream_index, self.duration)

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
        process, stderr_file, reader, stop_reader, messages, last_data = self._start_pipe(
            command, read_size=chunk_bytes, split_lines=False,
        )
        decoded_s = 0.0
        pending = bytearray()
        complete = False
        try:
            for payload in self._pipe_data(messages, last_data):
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
            self._wait_for_pipe(process, stderr_file, last_data, stream_index)
            complete = True
        finally:
            self._finish_active(process, reader, stop_reader, stderr_file, graceful=not complete)

    def read_gray_frames(
        self,
        stream_index: int | None,
        *,
        width: int,
        height: int,
        rate: int,
        max_frames: int,
        input_path: Path | None = None,
    ) -> Iterator[bytes]:
        """Yield bounded, packed 8-bit grayscale frames from a selected video source."""
        check_stop(self.job.stop)
        for name, value, maximum in (
            ("Breite", width, 320), ("Höhe", height, 320), ("Rate", rate, 25),
            ("Gesamtbilder", max_frames, 600),
        ):
            if type(value) is not int or not 1 <= value <= maximum:
                raise ValueError(f"{name} muss zwischen 1 und {maximum} liegen.")
        if stream_index is not None and (type(stream_index) is not int or stream_index < 0):
            raise ValueError("Videostreamindex muss eine nichtnegative ganze Zahl sein.")

        source = Path(input_path) if input_path is not None else self.file
        stream_map = f"0:{stream_index}" if stream_index is not None else "0:v:0"
        frame_bytes = width * height
        video_filter = f"scale={width}:{height},format=gray"
        if input_path is None:
            video_filter = f"fps={rate},{video_filter}"
        command = [
            str(self.ffmpeg), "-v", "error", "-i", str(source), "-map", stream_map,
            "-vf", video_filter, "-frames:v", str(max_frames),
            "-f", "rawvideo", "-pix_fmt", "gray", "-",
        ]
        process, stderr_file, reader, stop_reader, messages, last_data = self._start_pipe(
            command, read_size=frame_bytes * 16, split_lines=False,
        )
        pending = bytearray()
        frame_count = 0
        complete = False
        try:
            for payload in self._pipe_data(messages, last_data):
                pending.extend(payload)
                while len(pending) >= frame_bytes:
                    if frame_count >= max_frames:
                        raise MediaDecodeError("ffmpeg lieferte mehr Graubild-Frames als angefordert")
                    frame = bytes(pending[:frame_bytes])
                    del pending[:frame_bytes]
                    frame_count += 1
                    yield frame
            if pending:
                raise MediaDecodeError("ffmpeg lieferte unvollständige Graubild-Frames")
            self._wait_for_pipe(process, stderr_file, last_data, None)
            complete = True
        finally:
            self._finish_active(process, reader, stop_reader, stderr_file, graceful=not complete)

    def read_filter_lines(
        self,
        stream_index: int,
        audio_filter: str | None = None,
        *,
        video_filter: str | None = None,
        max_frames: int | None = None,
    ) -> Iterator[str]:
        """Yield audio or video filter metadata through the bounded decoder pipe."""
        check_stop(self.job.stop)
        if (audio_filter is None) == (video_filter is None):
            raise ValueError("Genau ein Audio- oder Videofilter muss angegeben sein.")
        if video_filter is not None:
            if type(stream_index) is not int or stream_index < 0:
                raise ValueError("Videostreamindex muss eine nichtnegative ganze Zahl sein.")
            if not isinstance(video_filter, str) or not video_filter.strip():
                raise ValueError("Videofilter darf nicht leer sein.")
            if type(max_frames) is not int or not 1 <= max_frames <= 250:
                raise ValueError("max_frames muss eine ganze Zahl von 1 bis 250 sein.")
            command = [
                str(self.ffmpeg), "-v", "error", "-i", str(self.file), "-map", f"0:{stream_index}",
                "-vf", video_filter, "-frames:v", str(max_frames), "-f", "null", "-",
            ]
            progress_stream = None
        else:
            if not isinstance(audio_filter, str) or not audio_filter.strip():
                raise ValueError("Audiofilter darf nicht leer sein.")
            if max_frames is not None:
                raise ValueError("max_frames ist nur für Videofilter zulässig.")
            self._audio_slot(stream_index)
            command = [
                str(self.ffmpeg), "-v", "error", "-i", str(self.file), "-map", f"0:{stream_index}",
                "-af", audio_filter, "-f", "null", "-",
            ]
            progress_stream = stream_index
        process, stderr_file, reader, stop_reader, messages, last_data = self._start_pipe(
            command, read_size=4096, split_lines=True,
        )
        complete = False
        pts_pattern = re.compile(r"pts_time:([-+]?(?:\d+(?:\.\d*)?|\.\d+))")
        try:
            for payload in self._pipe_data(messages, last_data):
                line = payload.decode("utf-8", errors="replace")
                if progress_stream is not None and (match := pts_pattern.search(line)):
                    self._update_decoded_progress(progress_stream, float(match.group(1)))
                yield line
            self._wait_for_pipe(process, stderr_file, last_data, progress_stream)
            complete = True
        finally:
            self._finish_active(process, reader, stop_reader, stderr_file, graceful=not complete)

    def read_idet_lines(self, stream_index: int, *, max_frames: int = 250) -> Iterator[str]:
        """Yield a bounded FFmpeg idet sample for one video stream."""
        yield from self.read_filter_lines(
            stream_index,
            video_filter="idet,metadata=mode=print:file=-",
            max_frames=max_frames,
        )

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
            raise RuntimeError("Analyse-Pipe-Leser konnte nicht beendet werden")

    def close(self) -> None:
        """Stop any still-active decoder and release its pipe, thread, and temporary stderr file."""
        process, reader, stop_reader, stderr_file = (
            self._active_process, self._active_reader, self._active_stop, self._active_stderr,
        )
        if process is None or reader is None or stop_reader is None or stderr_file is None:
            return
        self._finish_active(process, reader, stop_reader, stderr_file, graceful=False)
