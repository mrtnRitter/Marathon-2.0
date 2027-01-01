"""Tests for sampled per-track field-order measurements."""

# IMPORTS
import os
from pathlib import Path
import shutil
import subprocess
import threading

import pytest

from marathon.modules._job import JobStopped, ModuleJob
from marathon.modules.analyse.media import MediaAccess, MediaDecodeError
import marathon.modules.analyse.media as media_module
from analyse_media_fakes import FakeFFmpeg, FakeFFprobe


# FUNC
def _setup_media(tmp_path, monkeypatch, *, streams=None, output=b""):
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()
    probe = FakeFFprobe(tools_dir)
    ffmpeg = FakeFFmpeg(tools_dir)
    source = tmp_path / "asset.mp4"
    source.touch()
    stop = threading.Event()
    job = ModuleJob(str(source), {}, stop, tool_path=lambda _: tools_dir)
    probe.configure(monkeypatch, data={
        "format": {"duration": "1"},
        "streams": streams if streams is not None else [
            {"index": 7, "codec_type": "video"},
            {"index": 1, "codec_type": "audio", "channels": 2},
            {"index": 12, "codec_type": "video"},
        ],
    })
    ffmpeg.configure(monkeypatch, pcm=output)
    return tools_dir, ffmpeg, source, stop, job


def _assert_process_gone(pid_path):
    if os.name == "nt" or not pid_path.exists():
        return
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_path.read_text()), 0)


def test_media_access_exposes_idet_pipe_and_uses_fixed_bounded_arguments(tmp_path, monkeypatch):
    output = b"lavfi.idet.multiple.current_frame=tff\nlast=value"
    tools_dir, _, source, _, job = _setup_media(tmp_path, monkeypatch, output=output)
    media = MediaAccess(job, tools_dir, source)
    calls = []
    popen = media_module.subprocess.Popen

    def record_popen(command, *args, **kwargs):
        calls.append(command)
        return popen(command, *args, **kwargs)

    monkeypatch.setattr(media_module.subprocess, "Popen", record_popen)
    assert list(media.read_idet_lines(7)) == output.decode().splitlines()
    assert calls == [[
        str(media.ffmpeg), "-v", "error", "-i", str(source), "-map", "0:7",
        "-vf", "idet,metadata=mode=print:file=-", "-frames:v", "250", "-f", "null", "-",
    ]]
    assert media._active_process is None
    media.close()


@pytest.mark.parametrize("max_frames", [0, 251, True, 1.5, "2"])
def test_idet_pipe_rejects_invalid_frame_limits_before_starting_process(tmp_path, monkeypatch, max_frames):
    tools_dir, _, source, _, job = _setup_media(tmp_path, monkeypatch)
    media = MediaAccess(job, tools_dir, source)
    calls = []
    popen = media_module.subprocess.Popen

    def record_popen(command, *args, **kwargs):
        calls.append(command)
        return popen(command, *args, **kwargs)

    monkeypatch.setattr(media_module.subprocess, "Popen", record_popen)
    with pytest.raises(ValueError):
        list(media.read_idet_lines(7, max_frames=max_frames))
    assert calls == []
    media.close()


def test_idet_pipe_reports_nonzero_exit_after_metadata(tmp_path, monkeypatch):
    output = b"lavfi.idet.multiple.current_frame=tff\n"
    tools_dir, ffmpeg, source, _, job = _setup_media(tmp_path, monkeypatch, output=output)
    ffmpeg.configure(monkeypatch, mode="error", pcm=output)
    media = MediaAccess(job, tools_dir, source)

    with pytest.raises(MediaDecodeError, match="last ffmpeg line"):
        list(media.read_idet_lines(7, max_frames=1))

    assert media._active_process is None
    assert media._active_reader is None
    _assert_process_gone(ffmpeg.pid_path)
    media.close()


def test_stop_during_idet_read_reaps_process_and_releases_pipe(tmp_path, monkeypatch):
    output = (b"lavfi.idet.multiple.current_frame=tff\n" * 5000)
    tools_dir, ffmpeg, source, stop, job = _setup_media(tmp_path, monkeypatch, output=output)
    ffmpeg.configure(monkeypatch, pcm=output, chunk_size=64, chunk_delay_s=0.01)
    media = MediaAccess(job, tools_dir, source)
    lines = media.read_idet_lines(12)
    assert next(lines).startswith("lavfi.idet")
    stop.set()
    with pytest.raises(JobStopped):
        next(lines)
    assert media._active_process is None
    assert media._active_reader is None
    assert media._active_stderr is None
    _assert_process_gone(ffmpeg.pid_path)
    media.close()


def test_measure_counts_known_decoder_rows_per_video_track_and_ignores_unknown_rows():
    from marathon.modules.analyse.field_scan import measure

    probe = {"streams": [
        {"index": 7, "codec_type": "video", "field_order": "progressive"},
        {"index": 1, "codec_type": "audio"},
        {"index": 12, "codec_type": "video", "field_order": "tt"},
    ]}
    rows = {
        7: [
            "lavfi.idet.multiple.current_frame=tff",
            "lavfi.idet.multiple.current_frame=bff",
            "lavfi.idet.multiple.current_frame=progressive",
            "lavfi.idet.multiple.current_frame=undetermined",
            "lavfi.idet.multiple.current_frame=unknown",
            "lavfi.idet.single.current_frame=tff",
        ],
        12: ["lavfi.idet.multiple.current_frame=progressive", "lavfi.idet.multiple.current_frame=tff"],
    }

    class FakeMedia:
        def __init__(self):
            self.calls = []

        def read_idet_lines(self, stream_index, *, max_frames=250):
            self.calls.append((stream_index, max_frames))
            return iter(rows[stream_index])

    media = FakeMedia()
    result = measure(probe, {"max_frames": 19}, media)
    assert result == {"tracks": [
        {"track_index": 0, "stream_index": 7, "field_scan": {
            "interlaced_frames": 2, "progressive_frames": 1, "undetermined_frames": 1, "samples": 4,
        }},
        {"track_index": 1, "stream_index": 12, "field_scan": {
            "interlaced_frames": 1, "progressive_frames": 1, "undetermined_frames": 0, "samples": 2,
        }},
    ]}
    assert media.calls == [(7, 19), (12, 19)]


def test_measure_handles_missing_video_and_empty_decoder_output():
    from marathon.modules.analyse.field_scan import measure

    class FakeMedia:
        def __init__(self):
            self.calls = []

        def read_idet_lines(self, stream_index, *, max_frames=250):
            self.calls.append((stream_index, max_frames))
            return iter(())

    media = FakeMedia()
    assert measure({"streams": [{"index": 1, "codec_type": "audio"}]}, {}, media) == {"tracks": []}
    assert media.calls == []
    assert measure({"streams": [{"index": 4, "codec_type": "video"}]}, {}, media) == {
        "tracks": [{"track_index": 0, "stream_index": 4, "field_scan": {"samples": 0}}],
    }
    assert media.calls == [(4, 250)]


def test_measure_caps_recognized_rows_per_track_and_drains_decoder_output():
    from marathon.modules.analyse.field_scan import measure

    rows = [
        "lavfi.idet.multiple.current_frame=tff",
        "lavfi.idet.multiple.current_frame=bff",
        "lavfi.idet.single.current_frame=progressive",
        "lavfi.idet.multiple.current_frame=progressive",
        "lavfi.idet.multiple.current_frame=undetermined",
    ]

    class FakeMedia:
        def __init__(self):
            self.read_rows = 0

        def read_idet_lines(self, stream_index, *, max_frames):
            def lines():
                for row in rows:
                    self.read_rows += 1
                    yield row
            return lines()

    media = FakeMedia()
    result = measure(
        {"streams": [{"index": 7, "codec_type": "video"}]},
        {"max_frames": 2}, media,
    )

    assert result == {"tracks": [{
        "track_index": 0,
        "stream_index": 7,
        "field_scan": {
            "interlaced_frames": 2,
            "progressive_frames": 0,
            "undetermined_frames": 0,
            "samples": 2,
        },
    }]}
    assert media.read_rows == len(rows)


def test_measure_propagates_decoder_error_after_sample_limit():
    from marathon.modules.analyse.field_scan import measure

    class FakeMedia:
        def read_idet_lines(self, stream_index, *, max_frames):
            def lines():
                yield "lavfi.idet.multiple.current_frame=tff"
                yield "lavfi.idet.multiple.current_frame=bff"
                raise MediaDecodeError("decoder failed after metadata")
            return lines()

    with pytest.raises(MediaDecodeError, match="decoder failed after metadata"):
        measure(
            {"streams": [{"index": 7, "codec_type": "video"}]},
            {"max_frames": 1}, FakeMedia(),
        )


def test_real_field_scan_never_counts_more_than_each_configured_limit(tmp_path):
    from marathon.modules.analyse.field_scan import measure

    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if ffmpeg_path is None or ffprobe_path is None:
        pytest.skip("lokales FFmpeg und ffprobe werden benötigt")

    source = tmp_path / "field.mkv"
    subprocess.run([
        ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
        "-i", "testsrc2=size=64x64:rate=25", "-frames:v", "25", "-c:v", "ffv1", str(source),
    ], check=True, capture_output=True)
    tools_dir = Path(ffmpeg_path).parent
    job = ModuleJob(str(source), {}, threading.Event(), tool_path=lambda _: tools_dir)
    media = MediaAccess(job, tools_dir, source)
    try:
        reference_rows = list(media.read_idet_lines(0, max_frames=25))
        classifications = {
            "tff": "interlaced_frames",
            "bff": "interlaced_frames",
            "progressive": "progressive_frames",
            "undetermined": "undetermined_frames",
        }
        recognized = []
        for line in reference_rows:
            key, separator, value = line.partition("=")
            if (separator and key.strip() == "lavfi.idet.multiple.current_frame"
                    and value.strip() in classifications):
                recognized.append(classifications[value.strip()])

        assert len(recognized) >= 25
        for limit in (1, 2, 5, 25):
            expected = {"interlaced_frames": 0, "progressive_frames": 0, "undetermined_frames": 0}
            for category in recognized[:limit]:
                expected[category] += 1
            result = measure(
                media.probe, {"max_frames": limit}, media,
            )["tracks"][0]["field_scan"]
            assert result == {**expected, "samples": min(limit, len(recognized))}
            assert result["samples"] <= limit
    finally:
        media.close()


@pytest.mark.parametrize("max_frames", [0, 251, True, 1.5, "2"])
def test_measure_rejects_invalid_frame_limit(max_frames):
    from marathon.modules.analyse.field_scan import measure

    with pytest.raises(ValueError):
        measure({"streams": []}, {"max_frames": max_frames}, object())
