"""Pure video planning helpers for transcode profiles."""

# IMPORTS
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
import re


# EXCEPTIONS
class PlanError(Exception):
    """Carry the user-facing reason why an output cannot be planned."""


@dataclass(frozen=True)
class VideoSource:
    """Describe the probed video stream and its optional tags."""

    width: int
    height: int
    sar: Fraction
    fps: Fraction
    field_order: str | None
    color: Mapping[str, str]
    timecode: str | None


# STATIC
_NTSC_RATES = {"23.976": Fraction(24000, 1001), "29.97": Fraction(30000, 1001), "59.94": Fraction(60000, 1001)}
_DNXHD_RATE_LABELS = {
    "36": "23.976p, 24p, 25p",
    "45": "29.97p",
    "115": "23.976p, 24p",
    "120": "25p, 25i",
    "145": "29.97p, 29.97i",
    "175": "23.976p, 24p",
    "185": "25p, 25i",
    "220": "29.97p, 29.97i",
    "365": "50p",
    "440": "59.94p",
}
_DNXHD_SIZE = (1920, 1080)
_SCAN_FIELDS = {"Interlaced oberes zuerst": "tff", "Interlaced unteres zuerst": "bff"}
_SOURCE_FIELDS = {"tt": "tff", "tb": "tff", "bb": "bff", "bt": "bff"}
_COLOR_TAGS = ("colorspace", "color_primaries", "color_trc")
_PRORES_PROFILES = ("Proxy", "LT", "422", "HQ", "4444")


def _rate(label: str) -> Fraction:
    return _NTSC_RATES[label] if label in _NTSC_RATES else Fraction(label)


DNXHD_CLASSES: dict[str, dict] = {
    name + suffix: {
        "bitrate": int(name),
        "ten_bit": bool(suffix),
        "rates": tuple((_rate(label[:-1]), label[-1]) for label in labels.split(", ")),
        "info": f"1920×1080 · {labels} · {10 if suffix else 8} Bit",
    }
    for name, labels in _DNXHD_RATE_LABELS.items()
    for suffix in (("", "x") if int(name) >= 175 else ("",))
}


# FUNC
def _dnxhd_class(video: Mapping) -> str:
    return video.get("dnxhd_class", "185x")


def _fallback_rate(video: Mapping) -> Fraction:
    return _rate(video.get("fallback_fps", "25"))


def _target_field(video: Mapping) -> str | None:
    return _SCAN_FIELDS.get(video.get("scan"))


def fit(width: int, height: int, sar: Fraction, frame_width: int, frame_height: int) -> tuple[int, int]:
    """Fit a sample-aspect-corrected image inside a target frame."""
    display_width = Fraction(width) * sar
    scale = min(Fraction(frame_width, 1) / display_width, Fraction(frame_height, height))

    def even(value: Fraction) -> int:
        return max(2, round(value / 2) * 2)

    return min(frame_width, even(display_width * scale)), min(frame_height, even(Fraction(height) * scale))


def frame_size(video: Mapping, source: VideoSource | None) -> tuple[int, int]:
    """Resolve the fixed, source-sized, fallback, or DNxHD output frame."""
    if video.get("codec") == "DNxHD":
        return _DNXHD_SIZE
    if video.get("frame") != "Wie Quelle":
        return video.get("width", 1920), video.get("height", 1080)
    if source is None:
        return video.get("fallback_width", 1920), video.get("fallback_height", 1080)
    return source.width // 2 * 2, source.height // 2 * 2


def black_source(video: Mapping, duration_s: float) -> str:
    """Build the lavfi input for a source with no video stream."""
    width, height = frame_size(video, None)
    return f"color=c=black:s={width}x{height}:r={_fallback_rate(video)}:d={duration_s:.6f}"


def _check_dnxhd_rate(source: VideoSource | None, video: Mapping, target_field: str | None) -> None:
    fps = source.fps if source is not None else _fallback_rate(video)
    name = _dnxhd_class(video)
    scan = "i" if target_field else "p"
    if not any(kind == scan and abs(rate - fps) <= Fraction(1, 100) for rate, kind in DNXHD_CLASSES[name]["rates"]):
        display_fps = f"{float(fps):.3f}".rstrip("0").rstrip(".")
        raise PlanError(f"DNxHD {name} passt nicht zur Bildrate der Quelle ({display_fps})")


def _framing(source: VideoSource | None, video: Mapping, width: int, height: int) -> tuple[int, int, str | None]:
    is_dnxhd = video.get("codec") == "DNxHD"
    if source is None or (not is_dnxhd and video.get("frame") == "Wie Quelle"):
        return width, height, None
    mode = video.get("dnxhd_fit" if is_dnxhd else "fit", "Mit Balken")
    if mode in {"Mit Balken", "Einpassen"}:
        scaled_width, scaled_height = fit(source.width, source.height, source.sar, width, height)
        if (scaled_width, scaled_height) == (width, height):
            return width, height, None
        x, y = (width - scaled_width) // 4 * 2, (height - scaled_height) // 4 * 2
        return scaled_width, scaled_height, f"pad={width}:{height}:{x}:{y}:color=black"
    if mode in {"Beschneiden", "Füllen"}:
        display_width = source.width * source.sar
        scale = max(width / display_width, Fraction(height, source.height))
        scaled_width = round(display_width * scale / 2) * 2
        scaled_height = round(source.height * scale / 2) * 2
        if (scaled_width, scaled_height) == (width, height):
            return width, height, None
        x, y = (scaled_width - width) // 4 * 2, (scaled_height - height) // 4 * 2
        return scaled_width, scaled_height, f"crop={width}:{height}:{x}:{y}"
    return width, height, None


def _pixel_format(video: Mapping) -> str:
    codec = video.get("codec", "H.264")
    if codec in {"H.264", "H.265"}:
        return "yuv420p10le" if video.get("bit_depth") == "10 Bit" else "yuv420p"
    if codec == "ProRes":
        return "yuv444p10le" if video.get("prores_profile") == "4444" else "yuv422p10le"
    if codec == "DNxHD":
        return "yuv422p10le" if DNXHD_CLASSES[_dnxhd_class(video)]["ten_bit"] else "yuv422p"
    return {"444": "yuv444p10le", "HQX": "yuv422p10le"}.get(video.get("dnxhr_profile"), "yuv422p")


def video_filters(source: VideoSource | None, video: Mapping, profile_name: str) -> list[str]:
    """Plan the picture filters without changing the source frame rate or deinterlacing."""
    target_field = _target_field(video)
    source_field = _SOURCE_FIELDS.get(source.field_order) if source is not None else None
    if target_field and source_field and source_field != target_field:
        raise PlanError(f"Halbbild-Reihenfolge der Quelle passt nicht zum Profil {profile_name}")
    if video.get("codec") == "DNxHD":
        _check_dnxhd_rate(source, video, target_field)
    width, height, framing = _framing(source, video, *frame_size(video, source))
    scale = f"scale={width}:{height}:flags=lanczos"
    if target_field and source_field:
        scale += ":interl=1"
    if video.get("color", "BT.709") == "BT.709":
        scale += ":in_color_matrix=auto:out_color_matrix=bt709"
    filters = [scale]
    if framing:
        filters.append(framing)
    if target_field:
        filters.append(f"setfield={target_field}")
    return filters + ["setsar=1/1", f"format={_pixel_format(video)}"]


def nvenc_codec(video: Mapping) -> str | None:
    """Return the eligible NVENC encoder name, without probing hardware."""
    if _target_field(video):
        return None
    codec = video.get("codec", "H.264")
    if codec == "H.265":
        return "hevc_nvenc"
    if codec == "H.264" and video.get("bit_depth", "8 Bit") == "8 Bit":
        return "h264_nvenc"
    return None


def _bitrate_arg(value: str, multiplier: int = 1) -> str:
    suffix = "M"
    if value.endswith(("k", "M")):
        if multiplier == 1:
            return value
        value, suffix = value[:-1], value[-1]
    return f"{float(value.replace(',', '.')) * multiplier:g}{suffix}"


def _rate_args(video: Mapping, nvenc: bool) -> list[str]:
    mode = video.get("rate_control", "Variable Bitrate")
    if mode == "Konstante Qualität":
        quality = str(video.get("quality", 23))
        return ["-rc", "vbr", "-cq", quality, "-b:v", "0"] if nvenc else ["-crf", quality]
    value = video.get("bitrate", "10")
    bitrate = _bitrate_arg(value)
    buffer = video.get("bufsize")
    bufsize = _bitrate_arg(buffer) if buffer else _bitrate_arg(value, multiplier=2)
    if mode == "Konstante Bitrate":
        return (["-rc", "cbr"] if nvenc else []) + ["-b:v", bitrate, "-minrate", bitrate, "-maxrate", bitrate, "-bufsize", bufsize]
    maxrate = _bitrate_arg(video.get("maxrate", "10,5"))
    return (["-rc", "vbr"] if nvenc else []) + ["-b:v", bitrate, "-maxrate", maxrate, "-bufsize", bufsize]


def _codec_args(video: Mapping, container: str, encoder: str) -> list[str]:
    codec = video.get("codec", "H.264")
    if codec == "ProRes":
        profile = _PRORES_PROFILES.index(video.get("prores_profile", "HQ"))
        return ["-c:v", "prores_ks", "-profile:v", str(profile), "-vendor", "apl0"]
    if codec == "DNxHD":
        bitrate = DNXHD_CLASSES[_dnxhd_class(video)]["bitrate"]
        return ["-c:v", "dnxhd", "-b:v", f"{bitrate}M"]
    if codec == "DNxHR":
        profile = video.get("dnxhr_profile", "HQ").lower()
        return ["-c:v", "dnxhd", "-profile:v", f"dnxhr_{profile}"]
    hardware = nvenc_codec(video) if encoder == "nvenc" else None
    h264 = codec == "H.264"
    cpu = "libx264" if h264 else "libx265"
    profile = ("high" if h264 else "main") + ("10" if video.get("bit_depth") == "10 Bit" else "")
    args = ["-c:v", hardware or cpu, "-profile:v", profile]
    if hardware:
        args += ["-preset", video.get("nvenc_preset", "p5"), "-tune", "hq"]
    else:
        args += ["-preset", video.get("cpu_preset", "medium")]
    if not h264 and container in {"MP4", "MOV"}:
        args += ["-tag:v", "hvc1"]
    return args + _rate_args(video, hardware is not None)


def video_args(video: Mapping, container: str, encoder: str, source: VideoSource | None) -> list[str]:
    """Return output options for the codec, rate control, scan and color tags."""
    if encoder not in {"cpu", "nvenc"}:
        raise ValueError("encoder muss 'cpu' oder 'nvenc' sein")
    args = _codec_args(video, container, encoder)
    field = _target_field(video)
    if field:
        args += ["-flags", "+ildct+ilme"]
        if args[1] == "libx264":
            args += ["-x264-params", f"{field}=1"]
    args += ["-field_order", {"tff": "tt", "bff": "bb"}.get(field, "progressive")]
    if video.get("color", "BT.709") == "BT.709":
        for tag in _COLOR_TAGS:
            args += [f"-{tag}", "bt709"]
    elif source is not None:
        for tag in _COLOR_TAGS:
            value = source.color.get(tag)
            if value and value not in {"unknown", "unspecified", "reserved"}:
                args += [f"-{tag}", value]
    return args


def timecode_args(profile: Mapping, source_timecode: str | None) -> list[str]:
    """Write the configured new timecode or a syntactically valid source timecode."""
    timecode = profile.get("timecode", {})
    if timecode.get("mode") == "Neu":
        value = timecode.get("value", "00:00:00:00")
    elif source_timecode and re.fullmatch(r"\d{2}:\d{2}:\d{2}[:;]\d{2}", source_timecode):
        value = source_timecode
    else:
        return []
    args = ["-timecode", value]
    if profile.get("container", "MP4") in {"MP4", "MOV"}:
        args += ["-write_tmcd", "1"]
    return args
