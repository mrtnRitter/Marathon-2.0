"""Tests for the structured analysis measurement runner."""

# IMPORTS
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest

from marathon.modules._job import JobStopped, ModuleJob, RetryableError
from marathon.modules.analyse import measurement_run
from marathon.modules.analyse.media import MediaDecodeError, ProbeFailure


# CONFIG
_STATS = (11, 22, 33, 44)


# FUNC
def _stat(values=_STATS):
    return SimpleNamespace(st_dev=values[0], st_ino=values[1], st_size=values[2], st_mtime_ns=values[3])


def _job(*, stop=None, progress=None, metadata=None):
    return ModuleJob(
        "controlled-media.mov", {}, stop or Event(), tool_path=lambda _: Path("controlled-tools"),
        metadata=metadata or {}, on_progress=progress,
    )


def _resolved(measures):
    return [(tool_id, section, {}, measure) for tool_id, section, measure in measures]


def _install_stats(monkeypatch, values):
    stats = iter(values)
    monkeypatch.setattr(Path, "stat", lambda self: next(stats))


class _Media:
    def __init__(self, job, tool_dir, source, progress):
        self.probe = {"streams": []}
        self.closed = False
        self.progress = progress

    def close(self):
        self.closed = True


def test_two_measurements_merge_into_one_fresh_typed_result(monkeypatch):
    _install_stats(monkeypatch, [_stat(), _stat()])
    media_instances = []

    def make_media(*args):
        media = _Media(*args)
        media_instances.append(media)
        return media

    monkeypatch.setattr(measurement_run, "MediaAccess", make_media)
    first = lambda probe, profile, media: {"tracks": [{"track_index": 0, "stream_index": 3, "peak_dbfs": -4.0}]}
    second = lambda probe, profile, media: {"tracks": [{"track_index": 0, "stream_index": 3, "audible": True}]}
    reference_frame = lambda *_: {
        "similarity": 0.9, "time_s": 1.2, "samples": 4, "stream_index": 5,
    }

    result = measurement_run.run_measurements(
        _job(metadata={"analysis": {"stale": True}}),
        _resolved([("peak", "audio", first), ("audibility", "audio", second),
                   ("reference_frame", "reference_frame", reference_frame)]),
    )

    assert result.output == "measured"
    assert result.report is None
    assert set(result.metadata) == {"analysis"}
    assert result.metadata["analysis"] == {
        "source": {"size_bytes": 33, "mtime_ns": 44},
        "audio": {"tracks": [{"track_index": 0, "stream_index": 3, "peak_dbfs": -4.0, "audible": True}]},
        "reference_frame": {
            "similarity": 0.9, "time_s": 1.2, "samples": 4, "stream_index": 5, "tracks": [],
        },
    }
    assert len(media_instances) == 1
    assert media_instances[0].closed


@pytest.mark.parametrize("field_index", range(4))
def test_changed_file_identity_is_retryable_and_publishes_no_result(monkeypatch, field_index):
    changed = list(_STATS)
    changed[field_index] += 1
    _install_stats(monkeypatch, [_stat(), _stat(tuple(changed))])
    media_instances = []

    def make_media(*args):
        media = _Media(*args)
        media_instances.append(media)
        return media

    monkeypatch.setattr(measurement_run, "MediaAccess", make_media)
    resolved = _resolved([("peak", "audio", lambda *_: {"tracks": []})])

    with pytest.raises(RetryableError):
        measurement_run.run_measurements(_job(), resolved)

    assert media_instances[0].closed


def test_unreadable_start_file_returns_error_without_probing(monkeypatch):
    monkeypatch.setattr(Path, "stat", lambda self: (_ for _ in ()).throw(FileNotFoundError("missing")))
    probe_calls = []
    monkeypatch.setattr(measurement_run, "MediaAccess", lambda *args: probe_calls.append(args))

    result = measurement_run.run_measurements(_job(), _resolved([]))

    assert result.output == "error"
    assert result.metadata is None
    assert probe_calls == []


def test_probe_failure_returns_error_without_partial_analysis(monkeypatch):
    _install_stats(monkeypatch, [_stat()])
    monkeypatch.setattr(measurement_run, "MediaAccess", lambda *args: (_ for _ in ()).throw(ProbeFailure("unreadable")))

    result = measurement_run.run_measurements(_job(), _resolved([]))

    assert result.output == "error"
    assert result.metadata is None


def test_probe_timeout_uses_retryable_error(monkeypatch):
    _install_stats(monkeypatch, [_stat()])
    timeout = RetryableError("probe timeout")
    monkeypatch.setattr(measurement_run, "MediaAccess", lambda *args: (_ for _ in ()).throw(timeout))

    with pytest.raises(RetryableError) as raised:
        measurement_run.run_measurements(_job(), _resolved([]))

    assert raised.value is timeout


def test_media_decode_failure_is_retryable_and_media_is_closed(monkeypatch):
    _install_stats(monkeypatch, [_stat(), _stat()])
    media_instances = []

    def make_media(*args):
        media = _Media(*args)
        media_instances.append(media)
        return media

    monkeypatch.setattr(measurement_run, "MediaAccess", make_media)
    measure = lambda *_: (_ for _ in ()).throw(MediaDecodeError("decode failed"))

    with pytest.raises(RetryableError):
        measurement_run.run_measurements(_job(), _resolved([("audio", "audio", measure)]))

    assert media_instances[0].closed


def test_stop_before_probe_is_forwarded_unchanged(monkeypatch):
    stop = Event()
    stop.set()
    probe_calls = []
    monkeypatch.setattr(measurement_run, "MediaAccess", lambda *args: probe_calls.append(args))

    with pytest.raises(JobStopped):
        measurement_run.run_measurements(_job(stop=stop), _resolved([]))

    assert probe_calls == []


def test_stop_between_measurements_closes_media_and_publishes_nothing(monkeypatch):
    _install_stats(monkeypatch, [_stat()])
    media_instances = []

    def make_media(*args):
        media = _Media(*args)
        media_instances.append(media)
        return media

    monkeypatch.setattr(measurement_run, "MediaAccess", make_media)
    stop = Event()
    calls = []

    def first(*_):
        calls.append("first")
        stop.set()
        return {"tracks": []}

    def second(*_):
        calls.append("second")
        return {"tracks": []}

    with pytest.raises(JobStopped):
        measurement_run.run_measurements(
            _job(stop=stop), _resolved([("one", "audio", first), ("two", "audio", second)]),
        )

    assert calls == ["first"]
    assert media_instances[0].closed


def test_stop_before_result_prevents_publication(monkeypatch):
    _install_stats(monkeypatch, [_stat()])
    media_instances = []

    def make_media(*args):
        media = _Media(*args)
        media_instances.append(media)
        return media

    monkeypatch.setattr(measurement_run, "MediaAccess", make_media)
    stop = Event()

    def last(*_):
        stop.set()
        return {"tracks": []}

    with pytest.raises(JobStopped):
        measurement_run.run_measurements(_job(stop=stop), _resolved([("last", "audio", last)]))

    assert media_instances[0].closed


def test_invalid_measurement_structure_returns_error_without_partial_data(monkeypatch):
    _install_stats(monkeypatch, [_stat(), _stat()])
    media_instances = []

    def make_media(*args):
        media = _Media(*args)
        media_instances.append(media)
        return media

    monkeypatch.setattr(measurement_run, "MediaAccess", make_media)
    resolved = _resolved([("bad", "audio", lambda *_: {"tracks": [{"track_index": 0, "peak_dbfs": float("nan")}]})])

    result = measurement_run.run_measurements(_job(), resolved)

    assert result.output == "error"
    assert result.metadata is None
    assert media_instances[0].closed


def test_final_progress_reaches_one(monkeypatch):
    _install_stats(monkeypatch, [_stat(), _stat()])
    updates = []
    media_instances = []

    def make_media(*args):
        media = _Media(*args)
        media_instances.append(media)
        return media

    monkeypatch.setattr(measurement_run, "MediaAccess", make_media)
    measure = lambda probe, profile, media: (media.progress(0.5), {"tracks": []})[1]

    measurement_run.run_measurements(
        _job(progress=lambda done, rate, unit, eta: updates.append(done)),
        _resolved([("one", "audio", measure), ("two", "video", measure)]),
    )

    assert updates[-1] == 1.0
