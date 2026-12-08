from fractions import Fraction

import pytest

from marathon.modules.transcode import plan


PROFILE_NAMES = [
    "h264_10mbit_1080p",
    "h264_1_5mbit_1080p_vbr",
    "h264_5mbit_1080p",
]


def test_profiles_and_values():
    assert plan.profile_names() == PROFILE_NAMES
    profiles = {name: plan.load_profile(name) for name in PROFILE_NAMES}
    assert profiles[PROFILE_NAMES[0]] == {
        "container": "mp4",
        "faststart": True,
        "video": {
            "profile": "high", "pix_fmt": "yuv420p", "color": "bt709",
            "bitrate": "10M", "maxrate": "10.5M", "bufsize": "20M",
            "x264_preset": "medium", "frame": "1920x1080",
        },
        "nvenc": {"preset": "p5", "tune": "hq", "rc": "vbr"},
        "audio": {"codec": "aac", "bitrate": "320k", "sample_rate": 48000, "layout": "stereo"},
    }
    assert profiles[PROFILE_NAMES[1]]["video"]["bitrate"] == "1.5M"
    assert profiles[PROFILE_NAMES[1]]["video"]["maxrate"] == "3M"
    assert profiles[PROFILE_NAMES[1]]["video"]["bufsize"] == "3M"
    assert profiles[PROFILE_NAMES[2]]["video"]["bitrate"] == "5M"
    assert profiles[PROFILE_NAMES[2]]["video"]["maxrate"] == "5.25M"
    assert profiles[PROFILE_NAMES[2]]["video"]["bufsize"] == "10M"


def test_load_profile_rejects_unknown_name():
    with pytest.raises(ValueError, match=r"Profil missing: "):
        plan.load_profile("missing")


def test_load_profile_rejects_unknown_keys_and_missing_required(tmp_path, monkeypatch):
    monkeypatch.setattr(plan, "profiles_dir", tmp_path)
    (tmp_path / "extra.toml").write_text('container = "mp4"\nunknown = true\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"Profil extra: "):
        plan.load_profile("extra")
    (tmp_path / "missing.toml").write_text('container = "mp4"\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"Profil missing: "):
        plan.load_profile("missing")


def probe(streams, duration="12.5", format_tags=None):
    return {
        "streams": streams,
        "format": {"duration": duration, "tags": format_tags or {}},
    }


def video_stream(width=1920, height=1080, **extra):
    return {"codec_type": "video", "width": width, "height": height, **extra}


def test_analyse_interlaced_mxf_with_eight_mono_tracks():
    streams = [video_stream(field_order="tt", sample_aspect_ratio="1:1", duration="12.5", tags={"timecode": "01:02:03:04"})]
    streams.extend({"codec_type": "audio", "channels": 1, "channel_layout": "mono"} for _ in range(8))
    media = plan.analyse(probe(streams))
    assert media.width == 1920 and media.height == 1080
    assert media.sar == Fraction(1, 1)
    assert media.field_order == "tt" and media.duration == 12.5
    assert media.audio == ((1, "mono"),) * 8
    assert media.timecode == "01:02:03:04"


def test_analyse_pal_aspect_ratio_and_video_duration_fallback():
    media = plan.analyse(probe([video_stream(720, 576, sample_aspect_ratio="16:15", duration="8.25")], duration="N/A"))
    assert (media.width, media.height, media.sar, media.duration) == (720, 576, Fraction(16, 15), 8.25)


def test_analyse_without_audio_and_invalid_sar_defaults_to_square_pixels():
    media = plan.analyse(probe([video_stream(sample_aspect_ratio="0:1")]))
    assert media.audio == () and media.sar == Fraction(1, 1)


def test_analyse_rejects_missing_video():
    with pytest.raises(plan.Rejected, match="Kein Videobild"):
        plan.analyse(probe([{"codec_type": "audio", "channels": 2}]))


def test_analyse_rejects_unknown_dimensions():
    with pytest.raises(plan.Rejected, match="Bildgröße unbekannt"):
        plan.analyse(probe([{"codec_type": "video", "height": 1080}]))


def test_analyse_rejects_unknown_duration():
    with pytest.raises(plan.Rejected, match="Dauer unbekannt"):
        plan.analyse(probe([video_stream(duration="0")], duration="N/A"))


def test_fit_uses_sample_aspect_ratio_and_even_dimensions():
    assert plan.fit(720, 576, Fraction(16, 15), 1920, 1080) == (1440, 1080)
    assert plan.fit(1920, 1080, Fraction(1, 1), 1920, 1080) == (1920, 1080)
    assert plan.fit(101, 100, Fraction(3, 2), 200, 100) == (152, 100)


def test_downmix_stereo_and_5_1_layouts():
    assert plan.downmix_gains([(2, "stereo")]) == [(1.0, 0.0), (0.0, 1.0)]
    gains = plan.downmix_gains([(6, "5.1")])
    assert len(gains) == 6
    assert gains[3] == (0.0, 0.0)
    assert sum(left for left, _ in gains) == pytest.approx(1.0)
    assert sum(right for _, right in gains) == pytest.approx(1.0)


def test_downmix_mono_track_order_and_normalization():
    assert plan.downmix_gains([(1, "mono")]) == [(1.0, 1.0)]
    three = plan.downmix_gains([(1, "mono")] * 3)
    assert three[0][0] > three[0][1]
    assert three[1][1] > three[1][0]
    assert three[2][0] == three[2][1]
    assert max(sum(pair[side] for pair in three) for side in (0, 1)) == pytest.approx(1.0)
    eight = plan.downmix_gains([(1, "mono")] * 8)
    assert len(eight) == 8 and max(sum(pair[side] for pair in eight) for side in (0, 1)) == pytest.approx(1.0)


def test_downmix_unknown_layout_falls_back_and_normalizes():
    gains = plan.downmix_gains([(3, "mystery")])
    assert gains == [(0.3333, 0.3333)] * 3


def test_build_command_cpu_has_one_input_and_three_outputs():
    media = plan.MediaInfo(1920, 1080, Fraction(1), "tt", 12.5, ((1, "mono"),) * 8, "01:02:03;04")
    profiles = [plan.load_profile(name) for name in PROFILE_NAMES]
    args = plan.build_command("ffmpeg", "master.mxf", media, [(f"out{i}.mp4.part", profile) for i, profile in enumerate(profiles)], "cpu")
    assert args[:2] == ["ffmpeg", "-hide_banner"]
    assert args.count("-i") == 1 and args[args.index("-i") + 1] == "master.mxf"
    graph = args[args.index("-filter_complex") + 1]
    assert "split=3" in graph and "asplit=3" in graph and "bwdif=mode=send_frame:parity=tff:deint=all" in graph
    assert "[ain0][ain1][ain2][ain3][ain4][ain5][ain6][ain7]amerge=inputs=8[amerge]" in graph
    assert "[amerge]pan=stereo|c0=0.25*c0+0.25*c2+0.25*c4+0.25*c6|c1=0.25*c1+0.25*c3+0.25*c5+0.25*c7" in graph
    assert args.count("-map") == 6
    assert args.count("-f") == 3 and [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-f"] == ["mp4"] * 3
    assert args.count("-c:v") == 3
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-c:v"] == ["libx264"] * 3
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-b:v"] == ["10M", "1.5M", "5M"]
    assert args.count("-timecode") == 3 and args.count("-write_tmcd") == 3
    assert args.count("out0.mp4.part") == 1 and "-profile:v" in args and "-preset" in args


def test_build_command_nvenc_progressive_and_invalid_timecode():
    media = plan.MediaInfo(1920, 1080, Fraction(1), "progressive", 2.0, (), "not-a-timecode")
    profiles = [plan.load_profile(name) for name in PROFILE_NAMES]
    args = plan.build_command("ffmpeg", "source.mov", media, [(f"rendition{i}.part", profile) for i, profile in enumerate(profiles)], "nvenc")
    assert "split=3" in args[args.index("-filter_complex") + 1]
    assert "bwdif=" not in args[args.index("-filter_complex") + 1]
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-c:v"] == ["h264_nvenc"] * 3
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-b:v"] == ["10M", "1.5M", "5M"]
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-profile:v"] == ["high"] * 3
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-preset"] == ["p5"] * 3
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-tune"] == ["hq"] * 3
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-rc"] == ["vbr"] * 3
    assert args.count("-timecode") == 0
    assert "anullsrc=r=48000:cl=stereo,atrim=duration=2.000000" in args[args.index("-filter_complex") + 1]
    assert "atrim=duration=2.000000" in args[args.index("-filter_complex") + 1]


def test_build_command_timecode_must_match_ffmpeg_form():
    media = plan.MediaInfo(720, 576, Fraction(16, 15), None, 3.0, ((2, "stereo"),), "1:2:3:4")
    args = plan.build_command("ffmpeg", "pal.mov", media, [("out.part", plan.load_profile(PROFILE_NAMES[0]))], "cpu")
    assert "-timecode" not in args
    graph = args[args.index("-filter_complex") + 1]
    assert "amerge=" not in graph


def test_nvenc_probe_command_uses_profile_encoder_settings():
    args = plan.nvenc_probe_command("ffmpeg", plan.load_profile(PROFILE_NAMES[0]))
    assert args[0] == "ffmpeg" and "color=c=black:s=1920x1080:r=25" in args
    assert "h264_nvenc" in args and "-frames:v" in args and "-an" in args
    assert args[-2:] == ["-f", "null"] or args[-3:] == ["-f", "null", "-"]
    for option, value in (("-frames:v", "1"), ("-pix_fmt", "yuv420p"), ("-profile:v", "high"),
                          ("-preset", "p5"), ("-tune", "hq"), ("-rc", "vbr"), ("-b:v", "10M"),
                          ("-maxrate", "10.5M"), ("-bufsize", "20M")):
        assert args[args.index(option) + 1] == value
    assert args[-3:] == ["-f", "null", "-"]


@pytest.mark.parametrize("message", [
    "assertion failed", "not a encoding option", "not an encoding option", "UNRECOGNIZED OPTION",
    "unknown encoder", "error setting option", "error parsing options", "unable to parse option value",
    "no nvenc capable devices found", "cannot load nvcuda", "cannot load libcuda",
    "cannot load nvencodeapi", "driver does not support the required nvenc", "minimum required nvidia driver",
])
def test_is_permanent_error_matches_documented_messages(message):
    assert plan.is_permanent_error(message)


def test_is_permanent_error_rejects_transient_message():
    assert not plan.is_permanent_error("temporary network read failure")


def test_error_tail_keeps_last_five_nonempty_lines():
    assert plan.error_tail("one\n\n two \nthree\nfour\nfive\nsix\n") == "two | three | four | five | six"
    assert plan.error_tail("\n \n") == "ohne Meldung"
