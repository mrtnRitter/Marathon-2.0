"""Worker path translation tests."""

from copy import deepcopy

from marathon.common.worker_paths import PathMapping


def test_job_for_worker_translates_network_paths_without_mutating_input():
    from marathon.server.engine.path_translation import job_for_worker

    mapping = [PathMapping(r"\\srv\media", "/mnt/media")]
    network_path = r"\\srv\media\out"
    job = {
        "job_id": "job-1",
        "type_id": "copy_file",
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
