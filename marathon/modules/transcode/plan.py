"""Probe media and build one FFmpeg command for all outputs."""

# IMPORTS
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
import math
import re
from typing import Any

from marathon.common.version import app_name, app_version
from marathon.modules.transcode.plan_audio import audio_args, audio_plan, downmix_gains
from marathon.modules.transcode.plan_video import VideoSource, black_source, fit, timecode_args, video_args, video_filters


# EXCEPTIONS
class NotProcessable(Exception):
    """Raised when media cannot be processed."""


@dataclass(frozen=True)
class MediaInfo:
    """The streams and duration needed to build a transcode plan."""

    video: VideoSource | None
    audio: tuple[tuple[int, str | None], ...]
    duration: float


# FUNC
def _positive_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _positive_fraction(value: Any) -> Fraction | None:
    try:
        number = Fraction(str(value).replace(":", "/"))
    except (ValueError, ZeroDivisionError):
        return None
    return number if number > 0 else None


def _tag(tags: Any, key: str) -> str | None:
    if not isinstance(tags, Mapping):
        return None
    value = next((value for name, value in tags.items() if str(name).casefold() == key), None)
    return str(value) if value is not None else None


def _video_info(stream: Mapping[str, Any], format_data: Mapping[str, Any]) -> VideoSource:
    try:
        width, height = int(stream.get("width")), int(stream.get("height"))
    except (TypeError, ValueError, OverflowError):
        raise NotProcessable("Bildgröße unbekannt") from None
    if width <= 0 or height <= 0:
        raise NotProcessable("Bildgröße unbekannt")
    sar = _positive_fraction(stream.get("sample_aspect_ratio")) or Fraction(1)
    fps = _positive_fraction(stream.get("avg_frame_rate")) or _positive_fraction(stream.get("r_frame_rate")) or Fraction(0)
    color_tags = {"colorspace": "color_space", "color_primaries": "color_primaries", "color_trc": "color_transfer"}
    color = {key: str(stream[tag]) for key, tag in color_tags.items() if stream.get(tag)}
    candidates = (_tag(data.get("tags"), "timecode") for data in (format_data, stream))
    timecode = next((value for value in candidates if value and re.fullmatch(r"\d{2}:\d{2}:\d{2}[:;]\d{2}", value)), None)
    return VideoSource(width, height, sar, fps, stream.get("field_order"), color, timecode)


def analyse(probe: Mapping[str, Any]) -> MediaInfo:
    """Extract the first video stream, all audio streams, and playable duration."""
    streams = probe.get("streams")
    format_data = probe.get("format", {})
    if (
        not isinstance(streams, list)
        or any(not isinstance(stream, Mapping) for stream in streams)
        or not isinstance(format_data, Mapping)
    ):
        raise NotProcessable("Datei nicht lesbar: ffprobe-Ausgabe ungültig")
    video_stream = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if video_stream is None and not audio_streams:
        raise NotProcessable("Weder Bild noch Ton")
    video = _video_info(video_stream, format_data) if video_stream is not None else None
    duration = _positive_float(format_data.get("duration"))
    if duration is None and video_stream is not None:
        duration = _positive_float(video_stream.get("duration"))
    if duration is None:
        duration = max((_positive_float(stream.get("duration")) or 0 for stream in audio_streams), default=0)
    if not duration:
        raise NotProcessable("Dauer unbekannt")
    try:
        audio = tuple((int(stream.get("channels") or 0), stream.get("channel_layout")) for stream in audio_streams)
        if any(layout is not None and not isinstance(layout, str) for _, layout in audio):
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        raise NotProcessable("Datei nicht lesbar: ffprobe-Ausgabe ungültig") from None
    return MediaInfo(video, audio, duration)


def build_command(
    ffmpeg: str, source: str, media: MediaInfo,
    outputs: Sequence[tuple[str, Mapping[str, Any], str, str]],
) -> list[str]:
    """Build one invocation with one source input and scoped options for each output."""
    command = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", "error", "-nostats", "-progress", "pipe:1", "-i", source]
    filter_index = len(command)
    profiles = [profile for _, profile, _, _ in outputs]
    graph, audio_maps = audio_plan(media.audio, profiles, media.duration)
    video_outputs = [i for i, profile in enumerate(profiles) if profile.get("video", {}).get("enabled")]
    split_video = media.video is not None and len(video_outputs) > 1
    if split_video:
        graph.append(f"[0:v:0]split={len(video_outputs)}" + "".join(f"[vsrc{i}]" for i in video_outputs))

    for i, (path, profile, encoder, profile_name) in enumerate(outputs):
        container = profile.get("container", "MP4")
        if i in video_outputs:
            video = profile["video"]
            filters = video_filters(media.video, video, profile_name)
            if media.video is None:
                filters.insert(0, black_source(video, media.duration))
                input_label = ""
            else:
                input_label = f"[vsrc{i}]" if split_video else "[0:v:0]"
            graph.append(f"{input_label}{','.join(filters)}[v{i}]")
            command += ["-map", f"[v{i}]"] + video_args(video, container, encoder, media.video)
            command += timecode_args(profile, media.video.timecode if media.video else None)
        else:
            command += ["-vn"]
        for label in audio_maps[i]:
            command += ["-map", label]
        command += audio_args(profile)
        command += ["-map_metadata", "0"] if profile.get("metadata") else ["-map_metadata", "-1", "-map_chapters", "-1"]
        if container in {"MP4", "MOV", "M4A"}:
            command += ["-movflags", "+faststart"]
        command += ["-f", "ipod" if container == "M4A" else container.lower(), path]
    if graph:
        command[filter_index:filter_index] = ["-filter_complex", ";".join(graph)]
    return command


def nvenc_probe_command(ffmpeg: str, codec: str) -> list[str]:
    """Build a one-frame hardware availability probe for the selected NVENC codec."""
    return [ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-f", "lavfi",
            "-i", "color=c=black:s=1920x1080:r=25", "-frames:v", "1", "-an", "-pix_fmt", "yuv420p",
            "-c:v", codec, "-f", "null", "-"]


def is_permanent_error(message: str) -> bool:
    """Return whether ffmpeg reports a documented permanent failure."""
    lowered = message.casefold()
    if re.search(r"assertion.*failed", lowered, re.DOTALL):
        return True
    if re.search(r"\[\w+_nvenc\s+@[^\]\n]+\]\s+no capable devices found", lowered):
        return True
    return any(phrase in lowered for phrase in (
        "not a encoding option", "not an encoding option", "unrecognized option", "unknown encoder",
        "error setting option", "error parsing options", "unable to parse option value",
        "no nvenc capable devices found", "cannot load nvcuda", "cannot load libcuda",
        "cannot load nvencodeapi", "driver does not support the required nvenc",
        "minimum required nvidia driver",
    ))


def error_tail(text: str) -> str:
    """Return the last five nonempty trimmed error lines."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return " | ".join(lines[-5:]) if lines else "ohne Meldung"

# MAIN

# EXEC
