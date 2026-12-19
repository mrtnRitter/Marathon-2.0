"""Tests for profile-driven transcode audio planning."""

# IMPORTS
import pytest

from marathon.modules.transcode.plan_audio import audio_args, audio_plan


# FUNC
def _profile(container="MOV", **audio):
    return {"container": container, "audio": {"enabled": True, **audio}}


def test_first_two_channels_of_surround_source_are_mapped_without_downmix():
    graph, maps = audio_plan([(6, "5.1")], [_profile()], 1.0)
    assert graph[0].startswith("[0:a:0]aresample=48000")
    assert graph[-1].endswith("pan=stereo|c0=c0|c1=c1[a0_0]")
    assert maps == [["[a0_0]"]]
    assert not any("asplit=" in part for part in graph)


def test_two_stereo_streams_are_merged_in_order_into_four_mono_tracks():
    graph, maps = audio_plan([(2, "stereo"), (2, "stereo")], [_profile(layout="Mono", tracks=4)], 1.0)
    assert all(any(part.startswith(f"[0:a:{i}]aresample=48000") for part in graph) for i in range(2))
    assert any("amerge=inputs=2" in part for part in graph)
    assert maps == [[f"[a0_{i}]" for i in range(4)]]
    pans = [part[part.index("pan=mono"):] for part in graph if "pan=mono" in part]
    assert pans == [f"pan=mono|c0=c{i}[a0_{i}]" for i in range(4)]


def test_missing_stereo_channel_is_silent():
    graph, maps = audio_plan([(1, "mono")], [_profile()], 1.0)
    assert graph[-1].endswith("pan=stereo|c0=c0|c1=0*c0[a0_0]")
    assert maps == [["[a0_0]"]]


def test_silent_source_uses_output_sample_rate_duration_and_track_count():
    graph, maps = audio_plan([], [_profile(sample_rate="44100", tracks=2)], 1.25)
    assert graph[0].startswith("anullsrc=r=44100:cl=mono,atrim=duration=1.250000")
    assert maps == [["[a0_0]", "[a0_1]"]]
    assert all(any(part.endswith(f"pan=stereo|c0=0*c0|c1=0*c0{label}") for part in graph) for label in maps[0])


def test_wav_combines_two_stereo_tracks_into_a_single_four_channel_stream():
    graph, maps = audio_plan([(6, "5.1")], [_profile("WAV", tracks=2)], 1.0)
    assert graph[-1].endswith("pan=4C|c0=c0|c1=c1|c2=c2|c3=c3[a0_0]")
    assert maps == [["[a0_0]"]]


def test_wav_multichannel_uses_unordered_layout():
    for layout, tracks, count in (("Stereo", 3, 6), ("Mono", 9, 9)):
        graph, maps = audio_plan([(6, "5.1")], [_profile("WAV", layout=layout, tracks=tracks)], 1.0)
        terms = "|".join(f"c{i}=c{i}" if i < 6 else f"c{i}=0*c0" for i in range(count))
        assert graph[-1].endswith(f"pan={count}C|{terms}[a0_0]")
        assert maps == [["[a0_0]"]]

    for layout, count in (("Mono", 1), ("Stereo", 2)):
        graph, maps = audio_plan([(6, "5.1")], [_profile("WAV", layout=layout)], 1.0)
        terms = "|".join(f"c{i}=c{i}" for i in range(count))
        assert graph[-1].endswith(f"pan={layout.lower()}|{terms}[a0_0]")
        assert maps == [["[a0_0]"]]


def test_surround_downmix_keeps_existing_gains():
    graph, maps = audio_plan([(6, "5.1")], [_profile(mix="Mischung zu Stereo")], 1.0)
    assert graph[-1].endswith(
        "pan=stereo|c0=0.4142*c0+0.2929*c2+0.2929*c4|c1=0.4142*c1+0.2929*c2+0.2929*c5[a0_0]"
    )
    assert maps == [["[a0_0]"]]


def test_each_source_stream_is_split_only_between_enabled_outputs():
    profiles = [_profile(sample_rate="44100"), {}, _profile(sample_rate="96000")]
    graph, maps = audio_plan([(2, "stereo"), (2, "stereo")], profiles, 1.0)
    splits = [part for part in graph if "asplit=" in part]
    assert len(splits) == 2
    for index, split in enumerate(splits):
        assert split.startswith(f"[0:a:{index}]asplit=2")
        low, high = split.split("asplit=2")[1][1:-1].split("][")
        assert any(part.startswith(f"[{low}]aresample=44100") for part in graph)
        assert any(part.startswith(f"[{high}]aresample=96000") for part in graph)
    assert maps == [["[a0_0]"], [], ["[a2_0]"]]
    assert audio_args(profiles[0]) == ["-c:a", "aac", "-b:a", "320k", "-ar", "44100"]


def test_disabled_audio_does_not_plan_filters_or_maps():
    profile = _profile(enabled=False)
    assert audio_plan([(2, "stereo")], [profile, {}], 1.0) == ([], [[], []])
    assert audio_args(profile) == audio_args({}) == ["-an"]


def test_pcm_codec_matches_profile_bit_depth():
    profile = _profile("WAV", codec="PCM", bit_depth="24 Bit", sample_rate="48000")
    assert audio_args(profile) == ["-c:a", "pcm_s24le", "-ar", "48000"]
    assert audio_args(_profile("WAV", codec="PCM", bit_depth="16 Bit")) == ["-c:a", "pcm_s16le", "-ar", "48000"]


@pytest.mark.parametrize(("bitrate", "expected"), [
    ("320", "320k"), ("128,50", "128.5k"), ("320.0k", "320.0k"), ("0.5M", "0.5M"),
])
def test_aac_uses_kilobits_or_preserves_legacy_unit(bitrate: str, expected: str) -> None:
    assert audio_args(_profile(bitrate=bitrate)) == ["-c:a", "aac", "-b:a", expected, "-ar", "48000"]
