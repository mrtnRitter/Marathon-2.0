"""Contract tests for the pure transcode video planner."""

from dataclasses import replace
from fractions import Fraction

import pytest

from marathon.modules.transcode.plan_video import (
    PlanError, VideoSource, black_source, frame_size, nvenc_codec, timecode_args, video_args, video_filters,
)


SOURCE = VideoSource(1440, 1080, Fraction(1), Fraction(25), None, {}, None)
H264 = {"codec": "H.264", "frame": "Fest", "width": 1920, "height": 1080, "scan": "Progressiv"}
DNXHD = {"codec": "DNxHD", "dnxhd_class": "185x", "dnxhd_fit": "Mit Balken auffüllen", "scan": "Progressiv"}
TOP_FIRST = "Interlaced oberes zuerst"


@pytest.mark.parametrize(("fit_mode", "scale", "framing"), [
    ("Mit Balken auffüllen", "1440:1080", ["pad=1920:1080:240:0:color=black"]),
    ("Skalieren und beschneiden", "1920:1440", ["crop=1920:1080:0:180"]),
    ("Auf Bildgröße verzerren", "1920:1080", []),
])
def test_fixed_frame_modes(fit_mode: str, scale: str, framing: list[str]) -> None:
    """Scale and frame a 4:3 source according to the selected fit mode."""
    filters = video_filters(SOURCE, {**H264, "fit": fit_mode}, "Web")
    assert filters == [
        f"scale={scale}:flags=lanczos:in_color_matrix=auto:out_color_matrix=bt709",
        *framing, "setsar=1/1", "format=yuv420p",
    ]


def test_source_frame_rounds_down_without_framing() -> None:
    """Accidental fixed-size and fit values do not affect source-size mode."""
    source = replace(SOURCE, width=1441, height=1081)
    video = {**H264, "frame": "Wie Quelle", "fit": "Skalieren und beschneiden"}
    assert frame_size(video, source) == (1440, 1080)
    assert video_filters(source, video, "Web") == video_filters(
        source, {**H264, "width": 1440, "fit": "Auf Bildgröße verzerren"}, "Web",
    )


def test_progressive_source_to_top_first() -> None:
    """PsF scales progressively and marks and encodes top-first fields."""
    video = {**H264, "scan": TOP_FIRST}
    filters = video_filters(SOURCE, video, "Web")
    assert "setfield=tff" in filters
    assert not any("interl=" in value or "bwdif" in value for value in filters)
    args = video_args(video, "MP4", "cpu", SOURCE)
    assert args[args.index("-flags"):][:2] == ["-flags", "+ildct+ilme"]
    assert args[args.index("-x264-params"):][:2] == ["-x264-params", "tff=1"]
    assert args[args.index("-field_order"):][:2] == ["-field_order", "tt"]


def test_interlaced_order_mismatch() -> None:
    """Reject a request to reverse the field order of an interlaced source."""
    with pytest.raises(PlanError, match=r"^Halbbild-Reihenfolge der Quelle passt nicht zum Profil Web$"):
        video_filters(replace(SOURCE, field_order="bt"), {**H264, "scan": TOP_FIRST}, "Web")


def test_interlaced_same_order() -> None:
    """Scale by field when the source and target are both top first."""
    filters = video_filters(replace(SOURCE, field_order="tb"), {**H264, "scan": TOP_FIRST}, "Web")
    assert ":interl=1" in filters[0]
    assert "setfield=tff" in filters
    assert not any("bwdif" in value for value in filters)


def test_dnxhd_185x_at_25p() -> None:
    """The class fixes frame size, bitrate and pixel format."""
    assert frame_size({**DNXHD, "frame": "Wie Quelle"}, SOURCE) == (1920, 1080)
    filters = video_filters(SOURCE, {"codec": "DNxHD", "dnxhd_class": "185x", "fit": "Skalieren und beschneiden"}, "Master")
    assert "pad=1920:1080:240:0:color=black" in filters
    assert "format=yuv422p10le" in filters
    args = video_args(DNXHD, "MXF", "cpu", SOURCE)
    assert args[args.index("-b:v"):][:2] == ["-b:v", "185M"]


def test_dnxhd_uses_dnxhd_fit() -> None:
    """DNxHD fill crops to its fixed frame regardless of the other codecs' fit setting."""
    video = {**DNXHD, "dnxhd_fit": "Skalieren und beschneiden", "fit": "Mit Balken auffüllen", "frame": "Wie Quelle"}
    assert "crop=1920:1080:0:180" in video_filters(SOURCE, video, "Master")


@pytest.mark.parametrize(("source", "fallback_fps", "shown_fps"), [
    (replace(SOURCE, fps=Fraction(24)), "25", "24"),
    (replace(SOURCE, fps=Fraction(24000, 1001)), "25", "23.976"),
    (None, "24", "24"),
])
def test_dnxhd_rejects_incompatible_rate(source: VideoSource | None, fallback_fps: str, shown_fps: str) -> None:
    """Report the mismatching source or fallback frame rate in decimal form."""
    with pytest.raises(PlanError) as error:
        video_filters(source, {**DNXHD, "fallback_fps": fallback_fps}, "Master")
    assert str(error.value) == f"DNxHD 185x passt nicht zur Bildrate der Quelle ({shown_fps})"


def test_dnxhd_rejects_incompatible_target_scan() -> None:
    """A matching rate does not make a progressive-only class interlaced-capable."""
    with pytest.raises(PlanError, match=r"^DNxHD 36 passt nicht zur Bildrate der Quelle \(25\)$"):
        video_filters(None, {**DNXHD, "dnxhd_class": "36", "scan": TOP_FIRST}, "Master")


def test_black_uses_fallback_dimensions_and_rate() -> None:
    """The synthetic source uses the configured fallback without shortening its duration."""
    video = {**H264, "frame": "Wie Quelle", "fallback_width": 1280, "fallback_height": 720, "fallback_fps": "23.976"}
    assert black_source(video, 1.25) == "color=c=black:s=1280x720:r=24000/1001:d=1.250000"


@pytest.mark.parametrize(("encoder", "expected"), [
    ("cpu", ["-crf", "19"]), ("nvenc", ["-rc", "vbr", "-cq", "19", "-b:v", "0"]),
])
def test_constant_quality(encoder: str, expected: list[str]) -> None:
    """CPU and NVENC select constant quality with their own arguments."""
    args = video_args({**H264, "rate_control": "Konstante Qualität", "quality": 19}, "MP4", encoder, SOURCE)
    start = args.index(expected[0])
    assert args[start:start + len(expected)] == expected
    assert "-maxrate" not in args


def test_nvenc_excludes_h264_10_bit() -> None:
    """H.264 in 10 bit must be planned for the CPU."""
    assert nvenc_codec({**H264, "bit_depth": "10 Bit"}) is None


@pytest.mark.parametrize(("profile", "source_timecode", "expected"), [
    ({"container": "MOV", "timecode": {"mode": "Wie Quelle"}}, "01:00:00;00",
     ["-timecode", "01:00:00;00", "-write_tmcd", "1"]),
    ({"container": "MP4"}, "ungültig", []),
    ({"container": "MXF", "timecode": {"mode": "Neu", "value": "02:00:00:00"}}, None,
     ["-timecode", "02:00:00:00"]),
])
def test_timecode(profile: dict, source_timecode: str | None, expected: list[str]) -> None:
    """Keep a valid source timecode or write the new timecode for the target container."""
    assert timecode_args(profile, source_timecode) == expected


def test_source_color_keeps_known_tags_without_matrix_conversion() -> None:
    """Only known source tags are copied and the scale has no BT.709 override."""
    source = replace(SOURCE, color={"colorspace": "bt2020nc", "color_primaries": "bt2020", "color_trc": "unknown"})
    video = {**H264, "color": "Wie Quelle"}
    assert "color_matrix" not in video_filters(source, video, "Web")[0]
    args = video_args(video, "MP4", "cpu", source)
    assert args[args.index("-colorspace"):] == ["-colorspace", "bt2020nc", "-color_primaries", "bt2020"]


@pytest.mark.parametrize(("video", "expected"), [
    ({"bitrate": "0,5"}, ["-b:v", "0.5M", "-maxrate", "10.5M", "-bufsize", "1M"]),
    ({"bitrate": "010.00", "maxrate": "12,50", "bufsize": "15,50"},
     ["-b:v", "10M", "-maxrate", "12.5M", "-bufsize", "15.5M"]),
    ({"rate_control": "Konstante Bitrate", "bitrate": "0,5", "bufsize": "auto"},
     ["-b:v", "0.5M", "-minrate", "0.5M", "-maxrate", "0.5M", "-bufsize", "1M"]),
])
def test_video_rate_arguments(video: dict[str, str], expected: list[str]) -> None:
    args = video_args(video, "MP4", "cpu", SOURCE)
    start = args.index("-b:v")
    assert args[start:start + len(expected)] == expected


def test_nvenc_ignores_legacy_tune() -> None:
    args = video_args({**H264, "nvenc_tune": "ull"}, "MP4", "nvenc", SOURCE)
    assert args[args.index("-tune") + 1] == "hq"


@pytest.mark.parametrize(("buffer", "expected"), [
    ({"bufsize": "auto"}, "26M"), ({"bufsize": " AUTO "}, "26M"), ({}, "26M"),
    ({"bufsize": "20"}, "20M"),
])
def test_video_buffer_auto_uses_twice_bitrate(buffer: dict[str, str], expected: str) -> None:
    args = video_args({**H264, "bitrate": "13", **buffer}, "MP4", "cpu", SOURCE)
    assert args[args.index("-bufsize") + 1] == expected
