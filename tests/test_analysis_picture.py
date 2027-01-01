import numpy as np
import pytest

from marathon.modules.analyse.media import MediaDecodeError
from marathon.modules.analyse.picture_measurements import measure_black_bars, measure_reference_frame


class FakeMedia:
    def __init__(self, frames_by_stream=None, reference_frames=None):
        self.frames_by_stream = frames_by_stream or {}
        self.reference_frames = reference_frames or []
        self.calls = []

    def read_gray_frames(self, stream_index, *, width, height, rate, max_frames, input_path=None):
        self.calls.append({
            "stream_index": stream_index,
            "width": width,
            "height": height,
            "rate": rate,
            "max_frames": max_frames,
            "input_path": input_path,
        })
        frames = self.reference_frames if input_path is not None else self.frames_by_stream.get(stream_index, ())
        return iter(frames)


def gray_frame(top=0, bottom=0, middle=160, width=160, height=90):
    frame = np.full((height, width), middle, dtype=np.uint8)
    frame[:top, :] = 0
    if bottom:
        frame[-bottom:, :] = 0
    return frame.tobytes()


def video_probe(*streams):
    return {"streams": list(streams)}


class ClosingIterator:
    def __init__(self, values=(), error=None):
        self.values = iter(values)
        self.error = error
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        try:
            return next(self.values)
        except StopIteration:
            if self.error is not None:
                raise self.error
            raise

    def close(self):
        self.closed = True


def test_black_bars_use_smallest_consistent_edges_and_skip_fully_dark_frames():
    probe = video_probe(
        {"index": 3, "codec_type": "video", "height": 180},
        {"index": 4, "codec_type": "audio"},
        {"index": 9, "codec_type": "video", "height": 90},
    )
    media = FakeMedia({
        3: [gray_frame(10, 8), bytes(160 * 90), gray_frame(8, 6)],
        9: [gray_frame(2, 3)],
    })

    result = measure_black_bars(probe, {}, media)

    assert result == {"tracks": [{
        "track_index": 0,
        "stream_index": 3,
        "black_bars": {"top_px": 16, "bottom_px": 12, "samples": 2},
    }, {
        "track_index": 1,
        "stream_index": 9,
        "black_bars": {"top_px": 2, "bottom_px": 3, "samples": 1},
    }]}
    assert media.calls == [{
        "stream_index": 3, "width": 160, "height": 90, "rate": 1, "max_frames": 30, "input_path": None,
    }, {
        "stream_index": 9, "width": 160, "height": 90, "rate": 1, "max_frames": 30, "input_path": None,
    }]




def test_black_bar_rows_require_at_least_95_percent_dark_pixels():
    frame = np.full((90, 160), 200, dtype=np.uint8)
    frame[0, :152] = 16
    frame[0, 152:] = 17
    frame[1, :151] = 16
    frame[1, 151:] = 17
    media = FakeMedia({0: [frame.tobytes()]})

    result = measure_black_bars(video_probe({"index": 0, "codec_type": "video", "height": 90}), {}, media)

    assert result["tracks"][0]["black_bars"] == {"samples": 1, "top_px": 1, "bottom_px": 0}


def test_black_bars_without_usable_frames_only_reports_zero_samples():
    media = FakeMedia({0: [bytes(160 * 90)]})

    result = measure_black_bars(video_probe({"index": 0, "codec_type": "video", "height": 1080}), {}, media)

    assert result == {"tracks": [{
        "track_index": 0,
        "stream_index": 0,
        "black_bars": {"samples": 0},
    }]}


def test_black_bars_without_reported_height_omit_pixel_values():
    probe = video_probe({"index": 8, "codec_type": "video"})
    media = FakeMedia({8: [gray_frame(5, 4)]})

    result = measure_black_bars(probe, {}, media)

    assert result["tracks"][0]["black_bars"] == {"samples": 1}


def test_black_bars_without_video_streams_return_empty_tracks():
    media = FakeMedia()

    assert measure_black_bars(video_probe({"index": 1, "codec_type": "audio"}), {}, media) == {"tracks": []}
    assert media.calls == []


def test_reference_frame_reports_identical_match_and_reads_one_reference_frame(tmp_path):
    reference = np.arange(64 * 64, dtype=np.uint8).tobytes()
    reference_path = tmp_path / "reference.png"
    reference_path.write_bytes(b"synthetic reference marker")
    media = FakeMedia({5: [reference]}, [reference])
    probe = video_probe({"index": 5, "codec_type": "video"})

    result = measure_reference_frame(
        probe, {"reference_dir": tmp_path, "reference_name": "reference.png"}, media,
    )

    assert result == {"similarity": 1.0, "time_s": 0.0, "samples": 1, "stream_index": 5}
    assert len(media.calls) == 2
    assert media.calls[0] == {
        "stream_index": None, "width": 64, "height": 64, "rate": 5, "max_frames": 1, "input_path": reference_path,
    }
    assert media.calls[1] == {
        "stream_index": 5, "width": 64, "height": 64, "rate": 5, "max_frames": 100, "input_path": None,
    }


def test_reference_frame_chooses_earliest_equal_match(tmp_path):
    reference = np.full((64, 64), 30, dtype=np.uint8).tobytes()
    different = np.full((64, 64), 90, dtype=np.uint8).tobytes()
    (tmp_path / "ref.png").touch()
    media = FakeMedia({6: [different, reference, reference]}, [reference])

    result = measure_reference_frame(
        video_probe({"index": 6, "codec_type": "video"}),
        {"reference_dir": tmp_path, "reference_name": "ref.png", "scan_seconds": 1},
        media,
    )

    assert result == {"similarity": 1.0, "time_s": 0.2, "samples": 3, "stream_index": 6}
    assert media.calls[1]["max_frames"] == 5


def test_reference_frame_rejects_names_outside_reference_folder(tmp_path):
    reference_dir = tmp_path / "refs"
    reference_dir.mkdir()
    media = FakeMedia()

    with pytest.raises(ValueError):
        measure_reference_frame(
            video_probe({"index": 0, "codec_type": "video"}),
            {"reference_dir": reference_dir, "reference_name": "../outside.png"},
            media,
        )
    outside = tmp_path / "outside.png"
    outside.touch()
    (reference_dir / "link.png").symlink_to(outside)
    with pytest.raises(ValueError):
        measure_reference_frame(
            video_probe({"index": 0, "codec_type": "video"}),
            {"reference_dir": reference_dir, "reference_name": "link.png"},
            media,
        )
    assert media.calls == []


def test_reference_without_a_complete_frame_is_a_decode_error_and_closes(tmp_path):
    (tmp_path / "empty.png").touch()
    empty_reference = ClosingIterator()
    media = FakeMedia({0: [bytes(64 * 64)]}, empty_reference)

    with pytest.raises(MediaDecodeError, match="vollständigen"):
        measure_reference_frame(
            video_probe({"index": 0, "codec_type": "video"}),
            {"reference_dir": tmp_path, "reference_name": "empty.png"},
            media,
        )
    assert empty_reference.closed


def test_reference_generator_closes_when_decoding_fails(tmp_path):
    (tmp_path / "broken.png").touch()
    reference = bytes(64 * 64)
    failed_reference = ClosingIterator([reference], RuntimeError("decode failed after frame"))
    media = FakeMedia(reference_frames=failed_reference)

    with pytest.raises(RuntimeError, match="decode failed after frame"):
        measure_reference_frame(
            video_probe({"index": 0, "codec_type": "video"}),
            {"reference_dir": tmp_path, "reference_name": "broken.png"},
            media,
        )
    assert failed_reference.closed


def test_reference_frame_missing_configured_image_is_a_configuration_error(tmp_path):
    media = FakeMedia({2: [bytes(64 * 64)]})
    probe = video_probe({"index": 2, "codec_type": "video"})

    with pytest.raises(ValueError, match="Referenzbild"):
        measure_reference_frame(probe, {"reference_dir": tmp_path, "reference_name": "missing.png"}, media)
    assert measure_reference_frame(video_probe(), {}, media) == {"samples": 0}
    assert media.calls == []

    (tmp_path / "valid.png").touch()
    source_without_samples = FakeMedia(reference_frames=[bytes(64 * 64)])
    assert measure_reference_frame(
        video_probe({"index": 2, "codec_type": "video"}),
        {"reference_dir": tmp_path, "reference_name": "valid.png"},
        source_without_samples,
    ) == {"samples": 0}
