"""Pure planning helpers for transcode profiles and ffmpeg commands."""

# IMPORTS
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import re
import tomllib
from typing import Any

from marathon.common.version import app_name, app_version

# CONFIG
profiles_dir: Path = Path(__file__).with_name("profiles")

# FUNC
class Rejected(Exception):
    """Raised when media cannot be planned for transcoding."""


@dataclass(frozen=True)
class MediaInfo:
    """The media fields needed to build a transcode plan."""

    width: int
    height: int
    sar: Fraction
    field_order: str | None
    duration: float
    audio: tuple[tuple[int, str | None], ...]
    timecode: str | None


def profile_names() -> list[str]:
    """Return available profile names in alphabetical order."""
    return sorted(path.stem for path in profiles_dir.glob("*.toml") if path.is_file())


def load_profile(name: str) -> dict:
    """Load one profile and reject unknown or incomplete schema entries."""
    prefix = f"Profil {name}: "
    path = profiles_dir / f"{name}.toml"
    if Path(name).name != name or path not in profiles_dir.glob("*.toml"):
        raise ValueError(prefix + "Datei unbekannt")
    required = {
        "": {"container", "faststart"},
        "video": {"profile", "pix_fmt", "color", "bitrate", "maxrate", "bufsize", "x264_preset", "frame"},
        "nvenc": {"preset", "tune", "rc"},
        "audio": {"codec", "bitrate", "sample_rate", "layout"},
    }
    allowed = {
        "": {"container", "faststart", "video", "nvenc", "audio"},
        "video": required["video"],
        "nvenc": required["nvenc"],
        "audio": required["audio"],
    }
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(prefix + f"Datei ungültig: {exc}") from exc
    for section, required_keys in required.items():
        table = data if not section else data.get(section)
        if not isinstance(table, Mapping):
            raise ValueError(prefix + f"Pflichtwert fehlt: {section or 'Profil'}")
        unknown = set(table) - allowed[section]
        if unknown:
            key = sorted(unknown)[0]
            raise ValueError(prefix + f"Eintrag unbekannt: {section + '.' if section else ''}{key}")
        missing = required_keys - set(table)
        if missing:
            key = sorted(missing)[0]
            raise ValueError(prefix + f"Pflichtwert fehlt: {section + '.' if section else ''}{key}")
    return data


def _positive_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 else None


def _tag(tags: Any, key: str) -> str | None:
    if not isinstance(tags, Mapping):
        return None
    value = next((value for name, value in tags.items() if str(name).casefold() == key), None)
    return str(value) if value is not None else None


def analyse(probe: Mapping[str, Any]) -> MediaInfo:
    """Extract video, audio, aspect, duration, and timecode from ffprobe JSON."""
    streams = probe.get("streams", ())
    video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    if video is None:
        raise Rejected("Kein Videobild")
    try:
        width, height = int(video.get("width")), int(video.get("height"))
    except (TypeError, ValueError, OverflowError):
        raise Rejected("Bildgröße unbekannt") from None
    if width <= 0 or height <= 0:
        raise Rejected("Bildgröße unbekannt")
    ratio = video.get("sample_aspect_ratio")
    try:
        sar = Fraction(str(ratio).replace(":", "/")) if ratio else Fraction(1)
    except (ValueError, ZeroDivisionError):
        sar = Fraction(1)
    if sar <= 0:
        sar = Fraction(1)
    format_data = probe.get("format") or {}
    duration = _positive_float(format_data.get("duration"))
    if duration is None:
        duration = _positive_float(video.get("duration"))
    if duration is None:
        raise Rejected("Dauer unbekannt")
    audio = tuple(
        (int(stream.get("channels") or 0), str(stream["channel_layout"]) if stream.get("channel_layout") is not None else None)
        for stream in streams
        if stream.get("codec_type") == "audio"
    )
    timecode = _tag(format_data.get("tags"), "timecode") or _tag(video.get("tags"), "timecode")
    field_order = video.get("field_order")
    return MediaInfo(width, height, sar, str(field_order) if field_order is not None else None, duration, audio, timecode)


def fit(width: int, height: int, sar: Fraction, frame_width: int, frame_height: int) -> tuple[int, int]:
    """Fit a sample-aspect-corrected image inside a target frame."""
    display_width = Fraction(width) * sar
    scale = min(Fraction(frame_width, 1) / display_width, Fraction(frame_height, height))

    def even(value: Fraction) -> int:
        return max(2, round(value / 2) * 2)

    return min(frame_width, even(display_width * scale)), min(frame_height, even(Fraction(height) * scale))


_LAYOUTS = {
    "mono": ("FC",),
    "1.0": ("FC",),
    "stereo": ("FL", "FR"),
    "2.1": ("FL", "FR", "LFE"),
    "3.0": ("FL", "FR", "FC"),
    "3.0(back)": ("FL", "FR", "BC"),
    "4.0": ("FL", "FR", "FC", "BC"),
    "quad": ("FL", "FR", "BL", "BR"),
    "quad(side)": ("FL", "FR", "SL", "SR"),
    "5.0": ("FL", "FR", "FC", "BL", "BR"),
    "5.0(side)": ("FL", "FR", "FC", "SL", "SR"),
    "5.1": ("FL", "FR", "FC", "LFE", "BL", "BR"),
    "5.1(side)": ("FL", "FR", "FC", "LFE", "SL", "SR"),
    "6.1": ("FL", "FR", "FC", "LFE", "BC", "SL", "SR"),
    "7.1": ("FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"),
}
_LEFT = {"BL", "SL", "FLC", "TFL", "TBL"}
_RIGHT = {"BR", "SR", "FRC", "TFR", "TBR"}
_ZERO = {"LFE", "LFE2"}


def _layout_channels(channels: int, layout: str | None) -> tuple[str, ...]:
    names = _LAYOUTS.get(layout.casefold()) if layout else None
    if names is None and layout and "+" in layout:
        names = tuple(part.strip().upper() for part in layout.split("+"))
    if names is None or len(names) != channels:
        if channels == 1:
            return ("FC",)
        if channels == 2:
            return ("FL", "FR")
        return ("FC",) * channels
    return names


def downmix_gains(streams: Sequence[tuple[int, str | None]]) -> list[tuple[float, float]]:
    """Return normalized left/right gains for source channels in stream order."""
    stream_values = list(streams)
    total_channels = sum(max(0, channels) for channels, _ in stream_values)
    if total_channels == 1:
        return [(1.0, 1.0)]
    if len(stream_values) > 1 and all(channels == 1 for channels, _ in stream_values):
        gains = [(1.0, 0.0) if index % 2 == 0 else (0.0, 1.0) for index in range(len(stream_values))]
        if len(stream_values) % 2:
            gains[-1] = (0.7071, 0.7071)
    else:
        channels_in_order = [name for count, layout in stream_values for name in _layout_channels(count, layout)]
        gains = []
        for name in channels_in_order:
            if name == "FL":
                gains.append((1.0, 0.0))
            elif name == "FR":
                gains.append((0.0, 1.0))
            elif name in _ZERO:
                gains.append((0.0, 0.0))
            elif name in _LEFT:
                gains.append((0.7071, 0.0))
            elif name in _RIGHT:
                gains.append((0.0, 0.7071))
            else:
                gains.append((0.7071, 0.7071))
    peak = max(sum(left for left, _ in gains), sum(right for _, right in gains))
    if peak > 1:
        gains = [(left / peak, right / peak) for left, right in gains]
    return [(round(left, 4), round(right, 4)) for left, right in gains]


def _pan_filter(gains: Sequence[tuple[float, float]]) -> str:
    sides = []
    for side, position in (("c0", 0), ("c1", 1)):
        terms = [f"{round(gain, 4):g}*c{index}" for index, pair in enumerate(gains) if (gain := pair[position]) != 0]
        sides.append(f"{side}=" + "+".join(terms or ["0"]))
    return "pan=stereo|" + "|".join(sides)


def _valid_timecode(value: str | None) -> bool:
    return bool(value and re.fullmatch(r"\d{2}:\d{2}:\d{2}[:;]\d{2}", value))


def build_command(
    ffmpeg: str,
    source: str,
    media: MediaInfo,
    outputs: Sequence[tuple[str, Mapping[str, Any]]],
    encoder: str,
) -> list[str]:
    """Build one ffmpeg invocation for all rendition outputs."""
    if encoder not in {"cpu", "nvenc"}:
        raise ValueError("encoder must be 'cpu' or 'nvenc'")
    if not outputs:
        raise ValueError("at least one output is required")
    count = len(outputs)
    first_video = outputs[0][1]["video"]
    frame_width, frame_height = (int(value) for value in first_video["frame"].lower().split("x", 1))
    fitted_width, fitted_height = fit(media.width, media.height, media.sar, frame_width, frame_height)
    video_sources = [f"[vsrc{index}]" for index in range(count)]
    graph = [f"[0:v:0]split={count}" + "".join(video_sources)]
    for index, (_, profile) in enumerate(outputs):
        video_profile = profile["video"]
        filters = []
        if media.field_order in {"tt", "tb"}:
            filters.append("bwdif=mode=send_frame:parity=tff:deint=all")
        elif media.field_order in {"bb", "bt"}:
            filters.append("bwdif=mode=send_frame:parity=bff:deint=all")
        filters.append("scale=" + f"{fitted_width}:{fitted_height}:flags=lanczos:in_color_matrix=auto:out_color_matrix=bt709")
        if fitted_width < frame_width or fitted_height < frame_height:
            x = (frame_width - fitted_width) // 4 * 2
            y = (frame_height - fitted_height) // 4 * 2
            filters.append(f"pad={frame_width}:{frame_height}:{x}:{y}:color=black")
        filters.extend(("setsar=1/1", f"format={video_profile['pix_fmt']}"))
        graph.append(f"[vsrc{index}]" + ",".join(filters) + f"[v{index}]")
    if media.audio:
        audio_inputs = []
        for index in range(len(media.audio)):
            label = f"ain{index}"
            graph.append(f"[0:a:{index}]aresample=48000[{label}]")
            audio_inputs.append(f"[{label}]")
        if len(audio_inputs) > 1:
            graph.append("".join(audio_inputs) + f"amerge=inputs={len(audio_inputs)}[amerge]")
            source_label = "[amerge]"
        else:
            source_label = audio_inputs[0]
        pan = _pan_filter(downmix_gains(media.audio))
        outputs_labels = "".join(f"[a{index}]" for index in range(count))
        graph.append(f"{source_label}{pan},asplit={count}{outputs_labels}")
    else:
        duration = f"{media.duration:.6f}"
        outputs_labels = "".join(f"[a{index}]" for index in range(count))
        graph.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={duration},asplit={count}{outputs_labels}")
    args = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", "error", "-nostats", "-progress", "pipe:1", "-i", source, "-filter_complex", ";".join(graph)]
    for index, (path, profile) in enumerate(outputs):
        video = profile["video"]
        nvenc = profile["nvenc"]
        audio = profile["audio"]
        args.extend(("-map", f"[v{index}]", "-map", f"[a{index}]", "-c:v", "h264_nvenc" if encoder == "nvenc" else "libx264", "-profile:v", video["profile"]))
        if encoder == "nvenc":
            args.extend(("-preset", nvenc["preset"], "-tune", nvenc["tune"], "-rc", nvenc["rc"]))
        else:
            args.extend(("-preset", video["x264_preset"]))
        args.extend(("-b:v", video["bitrate"], "-maxrate", video["maxrate"], "-bufsize", video["bufsize"], "-colorspace", video["color"], "-color_primaries", video["color"], "-color_trc", video["color"], "-field_order", "progressive", "-c:a", audio["codec"], "-b:a", audio["bitrate"], "-ar", str(audio["sample_rate"]), "-map_metadata", "-1", "-map_chapters", "-1"))
        if _valid_timecode(media.timecode):
            args.extend(("-timecode", media.timecode, "-write_tmcd", "1"))
        if profile["faststart"]:
            args.extend(("-movflags", "+faststart"))
        args.extend(("-f", profile["container"], path))
    return args


def nvenc_probe_command(ffmpeg: str, profile: Mapping[str, Any]) -> list[str]:
    """Build the one-frame ffmpeg command used to probe NVENC support."""
    video = profile["video"]
    nvenc = profile["nvenc"]
    return [
        ffmpeg, "-hide_banner", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
        "color=c=black:s=1920x1080:r=25", "-frames:v", "1", "-an", "-pix_fmt", video["pix_fmt"],
        "-c:v", "h264_nvenc", "-profile:v", video["profile"], "-preset", nvenc["preset"],
        "-tune", nvenc["tune"], "-rc", nvenc["rc"], "-b:v", video["bitrate"],
        "-maxrate", video["maxrate"], "-bufsize", video["bufsize"], "-f", "null", "-",
    ]


def is_permanent_error(message: str) -> bool:
    """Return whether ffmpeg reports a documented permanent failure."""
    lowered = message.casefold()
    if re.search(r"assertion.*failed", lowered, re.DOTALL):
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
