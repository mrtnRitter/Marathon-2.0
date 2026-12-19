from fractions import Fraction

import pytest

from marathon.modules.transcode import plan


def _profile_values(bitrate="10", maxrate="10,5", bufsize=""):
    return {
        "container": "MP4", "metadata": False,
        "video": {"enabled": True, "bitrate": bitrate, "maxrate": maxrate, "bufsize": bufsize},
        "audio": {"enabled": True},
    }


def _video(**fields):
    return plan.VideoSource(1920, 1080, Fraction(1), Fraction(25),
                            fields.get("field_order"), {}, fields.get("timecode"))


def probe(streams, duration="12.5", format_tags=None):
    return {
        "streams": streams,
        "format": {"duration": duration, "tags": format_tags or {}},
    }


def video_stream(width=1920, height=1080, **extra):
    return {"codec_type": "video", "width": width, "height": height, **extra}


def test_analyse_interlaced_mxf_with_eight_mono_tracks():
    streams = [video_stream(field_order="tt", sample_aspect_ratio="1:1", avg_frame_rate="30000/1001", duration="12.5", tags={"timecode": "01:02:03:04"})]
    streams.extend({"codec_type": "audio", "channels": 1, "channel_layout": "mono"} for _ in range(8))
    media = plan.analyse(probe(streams))
    assert media.video.width == 1920 and media.video.height == 1080
    assert media.video.sar == Fraction(1, 1)
    assert media.video.field_order == "tt" and media.duration == 12.5
    assert media.audio == ((1, "mono"),) * 8
    assert media.video.timecode == "01:02:03:04"
    assert media.video.fps == Fraction(30000, 1001)


@pytest.mark.parametrize(("stream_timecode", "expected"), [("01:00:00:00", "01:00:00:00"), ("bad", None)])
def test_review_timecode_uses_first_valid_tag(stream_timecode, expected):
    media = plan.analyse(probe([video_stream(tags={"timecode": stream_timecode})], format_tags={"timecode": "bogus"}))
    assert media.video.timecode == expected


def test_analyse_pal_aspect_ratio_and_video_duration_fallback():
    media = plan.analyse(probe([video_stream(720, 576, sample_aspect_ratio="16:15", duration="8.25")], duration="N/A"))
    assert (media.video.width, media.video.height, media.video.sar, media.duration) == (720, 576, Fraction(16, 15), 8.25)


def test_analyse_without_audio_and_invalid_sar_defaults_to_square_pixels():
    media = plan.analyse(probe([video_stream(sample_aspect_ratio="0:1")]))
    assert media.audio == () and media.video.sar == Fraction(1, 1)


def test_analyse_audio_only_and_duration_fallback():
    media = plan.analyse(probe([{"codec_type": "audio", "channels": 2, "duration": "2.5"}], duration="N/A"))
    assert media.video is None and media.audio == ((2, None),) and media.duration == 2.5


@pytest.mark.parametrize("invalid_probe", [
    pytest.param({"streams": [None]}, id="null-stream"),
    pytest.param({"streams": "x"}, id="text-streams"),
    pytest.param({"streams": [video_stream(duration="2")], "format": []}, id="list-format"),
    pytest.param({"streams": [{"codec_type": "audio", "duration": "1", "channels": "unknown"}]}, id="invalid-channels"),
    pytest.param({"streams": [{"codec_type": "audio", "duration": "1", "channels": 2, "channel_layout": 42}]}, id="invalid-layout"),
])
def test_analyse_rejects_invalid_probe_structure(invalid_probe):
    with pytest.raises(plan.NotProcessable) as error:
        plan.analyse(invalid_probe)
    assert str(error.value) == "Datei nicht lesbar: ffprobe-Ausgabe ungültig"


def test_analyse_rejects_unknown_dimensions():
    with pytest.raises(plan.NotProcessable, match="Bildgröße unbekannt"):
        plan.analyse(probe([{"codec_type": "video", "height": 1080}]))


def test_analyse_rejects_unknown_duration():
    with pytest.raises(plan.NotProcessable, match="Dauer unbekannt"):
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


def test_build_command_mixed_containers_and_streams():
    media = plan.MediaInfo(_video(field_order="tt", timecode="01:02:03;04"), ((2, "stereo"),), 12.5)
    mp4 = _profile_values()
    wav = {"container": "WAV", "metadata": True, "video": {"enabled": False},
           "audio": {"enabled": True, "codec": "PCM", "bit_depth": "16 Bit"}}
    args = plan.build_command("ffmpeg", "master.mxf", media,
                              [("video.part", mp4, "cpu", "Video"), ("audio.part", wav, "cpu", "Audio")])
    assert args[:2] == ["ffmpeg", "-hide_banner"]
    assert args.count("-i") == 1 and args[args.index("-i") + 1] == "master.mxf"
    graph = args[args.index("-filter_complex") + 1]
    assert "asplit=2" in graph and "bwdif=" not in graph
    mp4_args, wav_args = args[:args.index("video.part")], args[args.index("video.part") + 1:]
    assert "libx264" in mp4_args and "aac" in mp4_args and "-timecode" in mp4_args
    assert [mp4_args[mp4_args.index(flag) + 1] for flag in ("-b:v", "-maxrate", "-bufsize")] == ["10M", "10.5M", "20M"]
    assert mp4_args[-2:] == ["-f", "mp4"]
    assert mp4_args[mp4_args.index("-map_metadata"):][:4] == ["-map_metadata", "-1", "-map_chapters", "-1"]
    assert "-vn" in wav_args and "pcm_s16le" in wav_args and "-timecode" not in wav_args
    assert wav_args[wav_args.index("-map_metadata") + 1] == "0"
    assert wav_args[-3:] == ["-f", "wav", "audio.part"]


def test_build_command_nvenc_progressive_and_invalid_timecode():
    media = plan.MediaInfo(_video(timecode="not-a-timecode"), (), 2.0)
    profiles = [_profile_values(), _profile_values("1.5M", "3M", "3M"), _profile_values("5M", "5.25M", "10M")]
    outputs = [(f"out{i}.part", profile, encoder, str(i))
               for i, (profile, encoder) in enumerate(zip(profiles, ["nvenc", "cpu", "nvenc"]))]
    args = plan.build_command("ffmpeg", "source.mov", media, outputs)
    graph = args[args.index("-filter_complex") + 1]
    assert "split=3" in graph and "bwdif=" not in graph
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-c:v"] == ["h264_nvenc", "libx264", "h264_nvenc"]
    assert [args[i + 1] for i, arg in enumerate(args[:-1]) if arg == "-b:v"] == ["10M", "1.5M", "5M"]
    assert "-timecode" not in args
    assert "anullsrc=r=48000:cl=mono,atrim=duration=2.000000" in graph


def test_build_command_uses_black_video_for_audio_only_source():
    media = plan.MediaInfo(None, ((2, "stereo"),), 3.0)
    profile = _profile_values() | {"audio": {"enabled": False}}
    args = plan.build_command("ffmpeg", "sound.wav", media, [("out.part", profile, "cpu", "Video")])
    graph = args[args.index("-filter_complex") + 1]
    assert "color=c=black:s=1920x1080:r=25:d=3.000000" in graph
    assert "[0:v:0]" not in graph and "-an" in args and args.count("-i") == 1


@pytest.mark.parametrize("codec", ["h264_nvenc", "hevc_nvenc"])
def test_nvenc_probe_command_uses_requested_encoder(codec):
    args = plan.nvenc_probe_command("ffmpeg", codec)
    assert args[0] == "ffmpeg" and "color=c=black:s=1920x1080:r=25" in args
    assert args[args.index("-c:v") + 1] == codec and "-an" in args
    assert args[args.index("-frames:v") + 1] == "1"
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


@pytest.mark.parametrize(("container", "expected"), [
    ("MP4", ["+faststart"]), ("MOV", ["+faststart"]), ("M4A", ["+faststart"]), ("WAV", []), ("MXF", []),
])
def test_faststart_follows_container_not_legacy_setting(container, expected):
    audio_only = container in {"WAV", "M4A"}
    pcm = container in {"WAV", "MXF"}
    profile = {"container": container, "faststart": not expected,
               "video": {"enabled": not audio_only, "codec": "DNxHR" if container == "MXF" else "H.264"},
               "audio": {"enabled": True, "codec": "PCM" if pcm else "AAC"}}
    media = plan.MediaInfo(_video(), ((2, "stereo"),), 1.0)
    args = plan.build_command("ffmpeg", "source.mov", media, [("out.part", profile, "cpu", "Test")])
    assert [args[i + 1] for i, arg in enumerate(args) if arg == "-movflags"] == expected
