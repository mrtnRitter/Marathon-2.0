"""Describe the transcode profile form and validate its visible values."""

# IMPORTS
from collections.abc import Collection, Mapping
from fractions import Fraction
import re
from typing import Any

from marathon.modules._profile_fields import field_errors, get_value, visible_fields
from marathon.modules.transcode.plan_video import DNXHD_CLASSES, FIT_CROP, FIT_PAD, FIT_STRETCH


# STATIC
_VIDEO = {"video.enabled": [True]}
_AUDIO = {"audio.enabled": [True]}
_H26X = _VIDEO | {"video.codec": ["H.264", "H.265"]}
_DNXHD = _VIDEO | {"video.codec": ["DNxHD"]}
_FRAME = _VIDEO | {"video.codec": ["H.264", "H.265", "ProRes", "DNxHR"]}
_FIXED_FRAME = _FRAME | {"video.frame": ["Fest"]}
_SOURCE_FRAME = _FRAME | {"video.frame": ["Wie Quelle"]}
_VARIABLE = "Variable Bitrate"
_CONSTANT = "Konstante Bitrate"
_QUALITY = "Konstante Qualität"
_RATE_FIELDS = _H26X | {"video.rate_control": [_VARIABLE, _CONSTANT]}
_AAC = _AUDIO | {"audio.codec": ["AAC"]}
_NEW_TIMECODE = _VIDEO | {"timecode.mode": ["Neu"]}
_PROGRESSIVE = "Progressiv"
_DNXHD_OPTIONS = list(DNXHD_CLASSES)
_FPS_OPTIONS = "23.976 24 25 29.97 30 50 59.94 60".split()
_VIDEO_CODECS = ["H.264", "H.265", "ProRes", "DNxHD", "DNxHR"]
_AUDIO_CODEC_CONTAINERS = {"AAC": ["MP4", "M4A"], "PCM": ["MXF", "WAV"]}
_DNXHD_PROGRESSIVE = [name for name, spec in DNXHD_CLASSES.items() if not any(kind == "i" for _, kind in spec["rates"])]
_MAX_AUDIO_TRACKS = 16
_BITRATE = re.compile(r"[0-9]+(?:[.,][0-9]+)?")
_TIMECODE = re.compile(r"[0-9]{2}:[0-9]{2}:[0-9]{2}[:;][0-9]{2}")


def _field(key: str, label: str, field_type: str, default: Any, **spec: Any) -> dict[str, Any]:
    return {"key": key, "label": label, "type": field_type, "default": default, "required": True, **spec}


def _fps_label(rate: Fraction) -> str:
    return f"{float(rate):.3f}".rstrip("0").rstrip(".")


def _option_rule(options: list[str], conditions: dict[str, list[Any]], allowed: Collection[str]) -> dict[str, Any]:
    return {"if": conditions, "options": [option for option in options if option in allowed]}


PROFILE_FIELDS: list[dict[str, Any]] = [
    *({"section": "Container", **field} for field in [
        _field("container", "Format", "select", "MP4", options=["MP4", "MOV", "MXF", "M4A", "WAV"]),
        _field("video.enabled", "Video", "bool", True),
        _field("audio.enabled", "Audio", "bool", True),
        _field("metadata", "Metadaten übernehmen", "bool", False),
    ]),
    *({"section": "Video", "visible_if": _VIDEO, **field} for field in [
        _field("video.codec", "Codec", "select", "H.264", options=_VIDEO_CODECS, options_if=[
            _option_rule(_VIDEO_CODECS, {"container": [container]}, allowed)
            for container, allowed in (("MP4", _H26X["video.codec"]), ("MXF", ["DNxHD", "DNxHR"]))
        ]),
        _field("video.bit_depth", "Bittiefe", "select", "8 Bit", options=["8 Bit", "10 Bit"], visible_if=_H26X),
        _field("video.rate_control", "Bitratenmodus", "select", _VARIABLE,
               options=[_VARIABLE, _CONSTANT, _QUALITY], visible_if=_H26X),
        _field("video.bitrate", "Bitrate (Mbit/s)", "text", "10", visible_if=_RATE_FIELDS),
        _field("video.maxrate", "Höchstrate (Mbit/s)", "text", "10,5", visible_if=_H26X | {"video.rate_control": [_VARIABLE]}),
        _field("video.quality", "Qualität", "number", 23, min=0, max=51,
               visible_if=_H26X | {"video.rate_control": [_QUALITY]}),
        _field("video.prores_profile", "ProRes-Profil", "select", "HQ", options=["Proxy", "LT", "422", "HQ", "4444"],
               visible_if=_VIDEO | {"video.codec": ["ProRes"]}),
        _field("video.dnxhd_class", "DNxHD-Klasse", "select", "185x", options=_DNXHD_OPTIONS, visible_if=_DNXHD),
        {"key": "video.dnxhd_info", "label": "Bild", "type": "info", "visible_if": _DNXHD,
         "text_from": "video.dnxhd_class", "texts": {key: DNXHD_CLASSES[key]["info"] for key in _DNXHD_OPTIONS}},
        _field("video.dnxhr_profile", "DNxHR-Profil", "select", "HQ", options=["LB", "SQ", "HQ", "HQX", "444"],
               visible_if=_VIDEO | {"video.codec": ["DNxHR"]}),
        _field("video.frame", "Bildgröße", "select", "Fest", options=["Wie Quelle", "Fest"], visible_if=_FRAME),
        _field("video.width", "Breite", "number", 1920, row="frame", visible_if=_FIXED_FRAME),
        _field("video.height", "Höhe", "number", 1080, row="frame", visible_if=_FIXED_FRAME),
        _field("video.fallback_width", "Breite ohne Quelle", "number", 1920,
               row="fallback_frame", visible_if=_SOURCE_FRAME),
        _field("video.fallback_height", "Höhe ohne Quelle", "number", 1080,
               row="fallback_frame", visible_if=_SOURCE_FRAME),
        _field("video.fallback_fps", "Bildrate ohne Quelle", "select", "25",
               options=_FPS_OPTIONS, options_if=[
                   _option_rule(_FPS_OPTIONS, {"video.codec": ["DNxHD"], "video.dnxhd_class": [name]},
                                {_fps_label(rate) for rate, _ in spec["rates"]})
                   for name, spec in DNXHD_CLASSES.items()
               ]),
        _field("video.fit", "Einpassung", "select", FIT_PAD, options=[FIT_PAD, FIT_CROP, FIT_STRETCH],
               visible_if=_FIXED_FRAME),
        _field("video.dnxhd_fit", "Einpassung", "select", FIT_PAD, options=[FIT_PAD, FIT_CROP],
               visible_if=_DNXHD),
        _field("video.scan", "Scan", "select", _PROGRESSIVE,
               options=[_PROGRESSIVE, "Interlaced oberes zuerst", "Interlaced unteres zuerst"], options_if=[
                   {"if": conditions, "options": [_PROGRESSIVE]} for conditions in (
                       {"video.codec": ["H.265"]}, {"video.codec": ["DNxHD"], "video.dnxhd_class": _DNXHD_PROGRESSIVE},
                   )
               ]),
        _field("video.color", "Farbraum", "select", "BT.709", options=["Wie Quelle", "BT.709"]),
        _field("timecode.mode", "Timecode", "select", "Wie Quelle", options=["Wie Quelle", "Neu"]),
        _field("timecode.value", "Start-Timecode", "text", "00:00:00:00", visible_if=_NEW_TIMECODE),
        _field("video.bufsize", "Puffer (Mbit)", "text", "auto",
               advanced=True, help="auto = 2 × Bitrate", visible_if=_RATE_FIELDS),
        _field("video.cpu_preset", "CPU-Preset", "select", "medium", advanced=True, visible_if=_H26X,
               options="ultrafast superfast veryfast faster fast medium slow slower veryslow".split()),
        _field("video.nvenc_preset", "NVENC-Preset", "select", "p5", advanced=True, visible_if=_H26X,
               options=[f"p{index}" for index in range(1, 8)]),
    ]),
    *({"section": "Audio", "visible_if": _AUDIO, **field} for field in [
        _field("audio.codec", "Codec", "select", "AAC", options=list(_AUDIO_CODEC_CONTAINERS), options_if=[
            {"if": {"container": containers}, "options": [codec]}
            for codec, containers in _AUDIO_CODEC_CONTAINERS.items()
        ]),
        _field("audio.bitrate", "Bitrate (kbit/s)", "text", "320", visible_if=_AAC),
        _field("audio.bit_depth", "Bittiefe", "select", "24 Bit", options=["16 Bit", "24 Bit"],
               visible_if=_AUDIO | {"audio.codec": ["PCM"]}),
        _field("audio.sample_rate", "Abtastrate", "select", "48000", options=["44100", "48000", "96000"]),
        _field("audio.layout", "Spuren", "select", "Stereo", options=["Stereo", "Mono"],
               options_if=[{"if": {"container": ["MXF"]}, "options": ["Mono"]}]),
        _field("audio.tracks", "Anzahl Spuren", "number", 1, min=1, max=_MAX_AUDIO_TRACKS),
        _field("audio.mix", "Belegung", "select", "Erste Kanäle", options=["Erste Kanäle", "Mischung zu Stereo"],
               visible_if=_AUDIO | {"audio.layout": ["Stereo"]},
               options_if=[{"if": {"audio.tracks": list(range(2, _MAX_AUDIO_TRACKS + 1))}, "options": ["Erste Kanäle"]}]),
    ]),
]


# FUNC
def validate_transcode_profile(values: Mapping[str, Any]) -> dict[str, str]:
    """Return the first error per visible field, including cross-field rules."""
    errors = field_errors(PROFILE_FIELDS, values)
    visible = {field["key"] for field in visible_fields(PROFILE_FIELDS, values)}

    def value(key: str) -> Any:
        return get_value(values, key)[1] if key in visible and key not in errors else None

    video_enabled, audio_enabled = value("video.enabled"), value("audio.enabled")
    if video_enabled is False and audio_enabled is False:
        errors["video.enabled"] = "Video oder Audio auswählen"

    container = value("container")
    video_codec = value("video.codec") if video_enabled is True else None
    audio_codec = value("audio.codec") if audio_enabled is True else None
    if ((container == "MP4" and video_codec in ("ProRes", "DNxHD", "DNxHR"))
            or (container == "MXF" and video_codec in ("H.264", "H.265", "ProRes"))):
        errors["video.codec"] = f"{container} erlaubt {video_codec} nicht"
    if (container, audio_codec) in (("MP4", "PCM"), ("MXF", "AAC"), ("M4A", "PCM"), ("WAV", "AAC")):
        errors["audio.codec"] = f"{container} erlaubt {audio_codec} nicht"
    if container == "MXF" and video_enabled is False:
        errors["container"] = "MXF braucht Video"
    if container in ("M4A", "WAV") and video_enabled is True:
        errors["container"] = f"{container} nur mit Audio"
    if container == "MXF" and audio_enabled is True and value("audio.layout") == "Stereo":
        errors["audio.layout"] = "MXF nur mit Mono-Spuren"

    for key in ("video.bitrate", "video.maxrate", "video.bufsize", "audio.bitrate"):
        bitrate = value(key)
        is_buffer = key == "video.bufsize"
        if bitrate in (None, "") or (is_buffer and bitrate.strip().casefold() == "auto"):
            continue
        if not _BITRATE.fullmatch(bitrate) or float(bitrate.replace(",", ".")) <= 0:
            errors[key] = "Zahl oder auto" if is_buffer else "Ungültige Bitrate"
    for key in ("video.width", "video.height", "video.fallback_width", "video.fallback_height"):
        size = value(key)
        if size is not None and not (2 <= size <= 8192 and size % 2 == 0):
            errors[key] = "Ungültige Bildgröße"

    scan = value("video.scan")
    if video_codec == "H.265" and scan is not None and scan != _PROGRESSIVE:
        errors["video.scan"] = "H.265 nur progressiv"
    dnxhd_class = value("video.dnxhd_class")
    if video_codec == "DNxHD" and dnxhd_class is not None:
        rates = DNXHD_CLASSES[dnxhd_class]["rates"]
        if scan is not None:
            kind, label = ("p", "progressiv") if scan == _PROGRESSIVE else ("i", "interlaced")
            if not any(rate_kind == kind for _, rate_kind in rates):
                errors["video.scan"] = f"DNxHD {dnxhd_class} gibt es nicht {label}"
        fps = value("video.fallback_fps")
        if fps is not None and not any(_fps_label(rate) == fps for rate, _ in rates):
            errors["video.fallback_fps"] = f"DNxHD {dnxhd_class} passt nicht zu {fps}"

    tracks = value("audio.tracks")
    if value("audio.mix") == "Mischung zu Stereo" and tracks is not None and tracks > 1:
        errors["audio.mix"] = "Mischung nur mit 1 Spur"
    timecode = value("timecode.value")
    if timecode is not None and not _TIMECODE.fullmatch(timecode):
        errors["timecode.value"] = "Ungültiger Timecode"
    return errors
