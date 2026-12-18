"""Worker path translation tests."""

from copy import deepcopy

import pytest
from sqlalchemy import text

from api_worker_helpers import _worker
from marathon.common.worker_paths import PathMapping


def test_job_for_worker_translates_network_paths_without_mutating_input():
    from marathon.server.engine.path_translation import job_for_worker

    mapping = [PathMapping(r"\\srv\media", "/mnt/media")]
    network_path = r"\\srv\media\out"
    job = {
        "job_id": "job-1",
        "type_id": "copy",
        "settings": {"target": network_path},
        "assets": [
            {
                "id": "asset-1",
                "name": "input.mxf",
                "path": r"\\srv\media\in\input.mxf",
                "metadata": {"path": r"\\srv\media\in\input.mxf", "source_path": r"\\srv\media\source.mxf"},
            },
            {
                "id": "asset-2",
                "name": "local.mxf",
                "path": "/local/input.mxf",
                "metadata": {"path": "/local/input.mxf", "source_path": "/local/source.mxf"},
            },
        ],
    }
    original = deepcopy(job)

    translated = job_for_worker(job, "Linux", mapping)
    assert translated["settings"]["target"] == "/mnt/media/out"
    assert translated["assets"][0]["path"] == "/mnt/media/in/input.mxf"
    assert translated["assets"][0]["metadata"] == {
        "path": "/mnt/media/in/input.mxf", "source_path": "/mnt/media/source.mxf",
    }
    assert translated["assets"][1]["path"] == "/local/input.mxf"
    assert translated["assets"][1]["metadata"] == {
        "path": "/local/input.mxf", "source_path": "/local/source.mxf",
    }
    assert job == original
    assert translated is not job
    assert translated["settings"] is not job["settings"]
    assert translated["assets"] is not job["assets"]
    assert translated["assets"][0] is not job["assets"][0]

    path_object_job = {
        **job,
        "settings": {"target": {"location": "network", "worker_id": None, "path": network_path}},
    }
    path_object_translated = job_for_worker(path_object_job, "Linux", mapping)
    assert path_object_translated["settings"]["target"] == "/mnt/media/out"

    windows_job = job_for_worker(job, "Windows", mapping)
    assert windows_job == job
    assert windows_job is not job
    assert windows_job["settings"] is not job["settings"]


def test_worker_path_to_unc_preserves_none_and_windows_paths():
    from marathon.server.engine.path_translation import worker_path_to_unc

    mapping = [PathMapping(r"\\srv\media", "/mnt/media")]
    assert worker_path_to_unc(None, "Linux", mapping) is None
    assert worker_path_to_unc("/mnt/media/out/a.mxf", "Linux", mapping) == r"\\srv\media\out\a.mxf"
    assert worker_path_to_unc("/local/a.mxf", "Linux", mapping) == "/local/a.mxf"
    assert worker_path_to_unc("/mnt/media/out/a.mxf", "Windows", mapping) == "/mnt/media/out/a.mxf"


@pytest.mark.parametrize(
    ("worker_id", "platform", "automatic"),
    [("server-worker", "Linux", True), ("server-worker", "Windows", False), ("worker-linux", "Linux", False)],
)
def test_worker_path_context_appends_automatic_mapping_only_for_linux_server_worker(
    db_engine, worker_id, platform, automatic,
):
    from marathon.server.engine.path_translation import worker_path_context

    _worker(db_engine, worker_id)
    share = r"\\srv\media"
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workers SET platform = :platform WHERE id = :worker_id"),
            {"platform": platform, "worker_id": worker_id},
        )
        connection.execute(
            text(
                "INSERT INTO worker_path_mappings (worker_id, share, share_key, local, position) "
                "VALUES (:worker_id, :share, :share, '/data/media', 0)"
            ),
            {"worker_id": worker_id, "share": share},
        )
        expected = [PathMapping(share, "/data/media")]
        if automatic:
            expected.append(PathMapping("*", "/mnt/marathon"))
        assert worker_path_context(connection, worker_id) == (platform, expected)


def test_job_for_worker_translates_only_mapped_rendition_target(monkeypatch):
    from marathon.modules import transcode
    from marathon.server.engine.path_translation import job_for_worker

    monkeypatch.setitem(transcode.MODULE, "settings", [{
        "key": "renditions", "type": "rows", "default": [],
        "columns": [{"key": "target", "type": "path"}],
    }])
    local_row = {"name": "local", "target": {"location": "local", "worker_id": "worker-a", "path": "/local"}}
    network_row = {"name": "network", "target": {"location": "network", "path": r"\\srv\media\out"}}
    job = {"type_id": "transcode", "settings": {"renditions": [local_row, network_row]}}
    original = deepcopy(job)

    translated = job_for_worker(job, "linux", [PathMapping(r"\\srv\media", "/mnt/media")])

    assert translated["settings"] == {"renditions": [local_row, {**network_row, "target": "/mnt/media/out"}]}
    assert job == original
