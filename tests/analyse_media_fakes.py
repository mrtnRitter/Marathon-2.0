"""Reusable fake ffprobe and ffmpeg executables for analysis module tests."""

# IMPORTS
import json
import os
from pathlib import Path
import sys


# FUNC
class FakeFFprobe:
    """Write a controllable ffprobe executable and its temporary configuration."""

    def __init__(self, tools_dir: Path) -> None:
        self.tools_dir = tools_dir
        self.path = tools_dir / "ffprobe"
        self.config_path = tools_dir / "probe.json"
        self.pid_path = tools_dir / "ffprobe.pid"
        self.path.write_text(
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys, time\n"
            "pathlib.Path(os.environ['ANALYSE_FFPROBE_PID']).write_text(str(os.getpid()))\n"
            "mode = os.environ.get('ANALYSE_FFPROBE_MODE', 'success')\n"
            "if mode == 'hang':\n    while True: time.sleep(0.05)\n"
            "if mode == 'delayed': time.sleep(float(os.environ.get('ANALYSE_FFPROBE_DELAY', '0.1')))\n"
            "if mode == 'error':\n    print('probe detail', file=sys.stderr); print('last probe line', file=sys.stderr); raise SystemExit(1)\n"
            "print(pathlib.Path(os.environ['ANALYSE_FFPROBE_JSON']).read_text())\n",
            encoding="utf-8",
        )
        self.path.chmod(0o755)
        self.configure()

    def configure(self, monkeypatch=None, *, mode: str = "success", data: dict | None = None, delay_s: float = 0.1) -> None:
        """Set behavior and probe JSON for the fake executable."""
        if data is None:
            data = {
                "format": {"duration": "1"},
                "streams": [
                    {"index": 0, "codec_type": "video", "duration": "1"},
                    {"index": 1, "codec_type": "audio", "channels": 2, "sample_rate": "48000", "duration": "1"},
                ],
            }
        self.config_path.write_text(json.dumps(data), encoding="utf-8")
        setter = monkeypatch.setenv if monkeypatch is not None else os.environ.__setitem__
        setter("ANALYSE_FFPROBE_MODE", mode)
        setter("ANALYSE_FFPROBE_DELAY", str(delay_s))
        setter("ANALYSE_FFPROBE_JSON", str(self.config_path))
        setter("ANALYSE_FFPROBE_PID", str(self.pid_path))


class FakeFFmpeg:
    """Write a controllable ffmpeg executable that emits configured PCM bytes."""

    def __init__(self, tools_dir: Path) -> None:
        self.tools_dir = tools_dir
        self.path = tools_dir / "ffmpeg"
        self.pcm_path = tools_dir / "pcm.bin"
        self.pid_path = tools_dir / "ffmpeg.pid"
        self.path.write_text(
            f"#!{sys.executable}\n"
            "import os, pathlib, sys, time\n"
            "pathlib.Path(os.environ['ANALYSE_FFMPEG_PID']).write_text(str(os.getpid()))\n"
            "mode = os.environ.get('ANALYSE_FFMPEG_MODE', 'success')\n"
            "if mode in ('hang', 'no_data'):\n    while True: time.sleep(0.05)\n"
            "if mode == 'delayed': time.sleep(float(os.environ.get('ANALYSE_FFMPEG_DELAY', '0.1')))\n"
            "data = pathlib.Path(os.environ['ANALYSE_FFMPEG_PCM']).read_bytes()\n"
            "size = int(os.environ.get('ANALYSE_FFMPEG_CHUNK', '4096'))\n"
            "delay = float(os.environ.get('ANALYSE_FFMPEG_CHUNK_DELAY', '0'))\n"
            "for start in range(0, len(data), size):\n"
            "    os.write(1, data[start:start + size])\n"
            "    if delay: time.sleep(delay)\n"
            "if mode == 'error':\n    print('ffmpeg detail', file=sys.stderr); print('last ffmpeg line', file=sys.stderr); raise SystemExit(7)\n",
            encoding="utf-8",
        )
        self.path.chmod(0o755)
        self.configure()

    def configure(
        self,
        monkeypatch=None,
        *,
        mode: str = "success",
        pcm: bytes = b"",
        delay_s: float = 0.1,
        chunk_size: int = 4096,
        chunk_delay_s: float = 0.0,
    ) -> None:
        """Set decoder mode, output PCM, and optional delays."""
        self.pcm_path.write_bytes(pcm)
        setter = monkeypatch.setenv if monkeypatch is not None else os.environ.__setitem__
        setter("ANALYSE_FFMPEG_MODE", mode)
        setter("ANALYSE_FFMPEG_DELAY", str(delay_s))
        setter("ANALYSE_FFMPEG_CHUNK", str(chunk_size))
        setter("ANALYSE_FFMPEG_CHUNK_DELAY", str(chunk_delay_s))
        setter("ANALYSE_FFMPEG_PCM", str(self.pcm_path))
        setter("ANALYSE_FFMPEG_PID", str(self.pid_path))
