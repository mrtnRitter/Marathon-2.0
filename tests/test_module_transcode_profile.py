"""Contract tests for the transcode profile form and validation."""

# IMPORTS
import pytest

from marathon.modules import build_catalog, transcode


# FUNC
def _defaults_with(**overrides):
    fields = transcode.MODULE["profiles"][0]["fields"]
    values = {}
    for key, value in ({field["key"]: field["default"] for field in fields if "default" in field} | overrides).items():
        target = values
        *parents, name = key.split(".")
        for parent in parents:
            target = target.setdefault(parent, {})
        target[name] = value
    return values


def test_transcode_profile_defaults_are_valid():
    assert transcode.validate_profile("transcode", _defaults_with()) == {}


@pytest.mark.parametrize(("overrides", "key", "message"), [
    ({"video.enabled": False, "audio.enabled": False}, "video.enabled", "Video oder Audio auswählen"),
    ({"video.codec": "ProRes", "audio.codec": "PCM"}, "container", "MP4 erlaubt ProRes nicht"),
    ({"audio.codec": "PCM"}, "container", "MP4 erlaubt PCM nicht"),
    ({"container": "MXF", "video.codec": "H.264", "audio.enabled": False}, "container", "MXF erlaubt H.264 nicht"),
    ({"container": "MXF", "video.codec": "DNxHR", "audio.layout": "Mono"}, "container", "MXF erlaubt AAC nicht"),
    ({"container": "MXF", "video.enabled": False, "audio.codec": "PCM", "audio.layout": "Mono"},
     "container", "MXF braucht Video"),
    ({"container": "MXF", "video.codec": "DNxHR", "audio.codec": "PCM"}, "audio.layout", "MXF nur mit Mono-Spuren"),
    ({"container": "WAV", "audio.codec": "PCM"}, "container", "WAV nur mit Audio"),
    ({"container": "M4A", "audio.enabled": False}, "container", "M4A nur mit Audio"),
    ({"container": "WAV", "video.enabled": False}, "container", "WAV erlaubt AAC nicht"),
    ({"container": "M4A", "video.enabled": False, "audio.codec": "PCM"}, "container", "M4A erlaubt PCM nicht"),
    ({"video.codec": "H.265", "video.scan": "Interlaced oberes zuerst"}, "video.scan", "H.265 nur progressiv"),
    ({"container": "MOV", "video.codec": "DNxHD", "video.dnxhd_class": "175x", "video.fallback_fps": "25"},
     "video.fallback_fps", "DNxHD 175x passt nicht zu 25"),
    ({"container": "MOV", "video.codec": "DNxHD", "video.dnxhd_class": "365", "video.fallback_fps": "50",
      "video.scan": "Interlaced unteres zuerst"}, "video.scan", "DNxHD 365 gibt es nicht interlaced"),
    ({"audio.mix": "Mischung zu Stereo", "audio.tracks": 2}, "audio.mix", "Mischung nur mit 1 Spur"),
    ({"video.bitrate": "0"}, "video.bitrate", "Ungültige Bitrate"),
    ({"video.maxrate": "10M"}, "video.maxrate", "Ungültige Bitrate"),
    ({"video.bitrate": "10M"}, "video.bitrate", "Ungültige Bitrate"),
    ({"video.bufsize": "1,2,3"}, "video.bufsize", "Ungültige Bitrate"),
    ({"audio.bitrate": "320k"}, "audio.bitrate", "Ungültige Bitrate"),
    ({"timecode.mode": "Neu", "timecode.value": "00-00-00-00"}, "timecode.value", "Ungültiger Timecode"),
    ({"video.width": 1921}, "video.width", "Ungültige Bildgröße"),
    ({"video.frame": "Wie Quelle", "video.fallback_height": 1081}, "video.fallback_height", "Ungültige Bildgröße"),
])
def test_transcode_profile_rejects_invalid_combinations(overrides, key, message):
    assert transcode.validate_profile("transcode", _defaults_with(**overrides)) == {key: message}


@pytest.mark.parametrize("overrides", [
    {"video.bitrate": "0,5", "video.maxrate": "1.2", "video.bufsize": "", "audio.bitrate": "320",
     "faststart": False, "video.nvenc_tune": "ull"},
    {"video.bitrate": "10", "video.bufsize": "20,5", "video.fit": "Beschneiden"},
    {"video.rate_control": "Konstante Qualität", "video.bitrate": "falsch"},
    {"video.enabled": False, "video.codec": "ProRes", "video.width": 1},
    {"audio.enabled": False, "audio.codec": "PCM", "audio.mix": "Mischung zu Stereo", "audio.tracks": 2},
    {"container": "MOV", "video.codec": "DNxHD", "video.dnxhd_class": "220x", "video.fallback_fps": "29.97",
     "video.scan": "Interlaced oberes zuerst", "timecode.mode": "Neu", "timecode.value": "00:00:00;00"},
])
def test_transcode_profile_accepts_compatible_values_and_ignores_hidden_values(overrides):
    assert transcode.validate_profile("transcode", _defaults_with(**overrides)) == {}


def test_transcode_profile_catalog_preserves_field_order_and_metadata():
    fields = build_catalog([transcode])[0]["profiles"][0]["fields"]
    assert [field["key"] for field in fields] == """
        video.enabled audio.enabled container metadata
        video.codec video.bit_depth video.rate_control video.bitrate video.maxrate video.quality video.prores_profile
        video.dnxhd_class video.dnxhd_info video.dnxhr_profile video.frame video.width video.height
        video.fallback_width video.fallback_height video.fallback_fps video.fit video.dnxhd_fit
        video.scan video.color timecode.mode timecode.value video.bufsize video.cpu_preset video.nvenc_preset
        audio.codec audio.bitrate audio.bit_depth audio.sample_rate audio.layout audio.tracks audio.mix
    """.split()
    assert all("placement" not in field for field in fields[:2])
    assert [field["section"] for field in fields] == ["Container"] * 4 + ["Video"] * 25 + ["Audio"] * 7
    assert [field["key"] for field in fields if not field.get("required")] == ["video.dnxhd_info", "video.bufsize"]
    assert [field["key"] for field in fields if field.get("advanced")] == [
        "video.bufsize", "video.cpu_preset", "video.nvenc_preset",
    ]
    assert {field["key"]: field["row"] for field in fields if "row" in field} == {
        "video.enabled": "streams", "audio.enabled": "streams", "video.width": "frame", "video.height": "frame",
        "video.fallback_width": "fallback_frame", "video.fallback_height": "fallback_frame",
    }
    by_key = {field["key"]: field for field in fields}
    labels = {
        "container": "Format", "video.rate_control": "Bitratenmodus", "video.bitrate": "Bitrate (Mbit/s)",
        "video.maxrate": "Höchstrate (Mbit/s)", "video.bufsize": "Puffer (Mbit)", "video.scan": "Scan",
        "video.fallback_width": "Breite ohne Quelle", "video.fallback_height": "Höhe ohne Quelle",
        "video.fallback_fps": "Bildrate ohne Quelle", "audio.bitrate": "Bitrate (kbit/s)",
    }
    assert {key: by_key[key]["label"] for key in labels} == labels
    for key, default in {"video.bitrate": "10", "video.maxrate": "10,5", "audio.bitrate": "320"}.items():
        assert by_key[key]["default"] == default
    buffer = by_key["video.bufsize"]
    assert "default" not in buffer and buffer["required"] is False and buffer["help"] == "Leer = 2 × Bitrate"
    for key, options in (("video.fit", ["Mit Balken", "Beschneiden", "Strecken"]),
                         ("video.dnxhd_fit", ["Mit Balken", "Beschneiden"])):
        assert by_key[key]["options"] == options and by_key[key]["default"] == "Mit Balken"
    assert by_key["video.dnxhd_class"]["options"] == "36 45 115 120 145 175 175x 185 185x 220 220x 365 365x 440 440x".split()
    info = by_key["video.dnxhd_info"]
    assert info["text_from"] == "video.dnxhd_class"
    assert info["texts"]["185x"] == "1920×1080 · 25p, 25i · 10 Bit"
    for key, minimum, maximum in [("video.quality", 0, 51), ("audio.tracks", 1, 16)]:
        assert (by_key[key]["min"], by_key[key]["max"]) == (minimum, maximum)
