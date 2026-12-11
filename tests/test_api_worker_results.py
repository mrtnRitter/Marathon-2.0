"""Worker job progress and result API tests."""

import pytest
from sqlalchemy import text

from api_worker_helpers import api_client, _batch_job, _headers, _job, _row, _worker, headers


def test_start_endpoint(api_client, db_engine):
    job_id, _, _ = _job(db_engine)
    response = api_client.post(f"/api/v1/worker/jobs/{job_id}/start", headers=headers,
                               json={"worker_id": "worker-1"})
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    cancelled, _, _ = _job(db_engine)
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET status = 'cancelled' WHERE id = :id"), {"id": cancelled})
    invalid = api_client.post(f"/api/v1/worker/jobs/{cancelled}/start", headers=headers,
                              json={"worker_id": "worker-1"})
    missing = api_client.post("/api/v1/worker/jobs/missing/start", headers=headers,
                              json={"worker_id": "worker-1", "availability_revision": 0})
    assert invalid.status_code == 409
    assert invalid.json() == {"detail": "Job nicht mehr gültig"}
    assert missing.status_code == 404


def test_progress_endpoint(api_client, db_engine):
    job_id, _, _ = _job(db_engine, status="running")
    response = api_client.post(f"/api/v1/worker/jobs/{job_id}/progress", headers=headers,
                               json={"worker_id": "worker-1", "progress": 45, "log": ["working"]})
    assert response.status_code == 200
    assert response.json() == {"cancel": False}
    job = _row(db_engine, "jobs", "id", job_id)
    assert job["progress"] == 45
    with db_engine.connect() as connection:
        log = connection.execute(text("SELECT job_id, module_id, level, text FROM log_lines WHERE job_id = :id AND text = :text"),
                                 {"id": job_id, "text": "working"}).mappings().one()
    assert dict(log) == {"job_id": job_id, "module_id": "copy", "level": "info", "text": "working"}

    with db_engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET status = 'cancelling' WHERE id = :id"), {"id": job_id})
    cancelling = api_client.post(f"/api/v1/worker/jobs/{job_id}/progress", headers=headers,
                                 json={"worker_id": "worker-1", "progress": 50})
    assert cancelling.status_code == 200
    assert cancelling.json() == {"cancel": True}
    _worker(db_engine, "worker-2")
    foreign = api_client.post(f"/api/v1/worker/jobs/{job_id}/progress", headers=_headers("worker-2"),
                              json={"worker_id": "worker-2", "progress": 50})
    missing = api_client.post("/api/v1/worker/jobs/missing/progress", headers=headers,
                              json={"worker_id": "worker-1", "progress": 50})
    assert foreign.status_code == 403
    assert missing.status_code == 404


def test_progress_endpoint_stores_and_overwrites_optional_metrics(api_client, db_engine):
    job_id, _, _ = _job(db_engine, status="running")
    route = f"/api/v1/worker/jobs/{job_id}/progress"

    first = api_client.post(route, headers=headers, json={
        "worker_id": "worker-1", "done": 0.25, "rate": 1.5, "unit": "MB/s", "eta_s": 8,
    })
    assert first.status_code == 200
    assert first.json() == {"cancel": False}
    with db_engine.connect() as connection:
        progress = connection.execute(
            text("SELECT done, rate, rate_unit, eta_s FROM job_progress WHERE job_id = :job_id"),
            {"job_id": job_id},
        ).mappings().one()
    assert dict(progress) == {"done": 0.25, "rate": 1.5, "rate_unit": "MB/s", "eta_s": 8}
    assert _row(db_engine, "jobs", "id", job_id)["progress"] == 0

    second = api_client.post(route, headers=headers, json={
        "worker_id": "worker-1", "done": 0.75, "rate": 3.25, "unit": "fps", "eta_s": 2,
    })
    assert second.status_code == 200
    assert second.json() == {"cancel": False}
    with db_engine.connect() as connection:
        progress = connection.execute(
            text("SELECT done, rate, rate_unit, eta_s FROM job_progress WHERE job_id = :job_id"),
            {"job_id": job_id},
        ).mappings().one()
    assert dict(progress) == {"done": 0.75, "rate": 3.25, "rate_unit": "fps", "eta_s": 2}
    assert _row(db_engine, "jobs", "id", job_id)["progress"] == 0


@pytest.mark.parametrize(("field", "value"), [
    ("done", -0.01), ("done", 1.01), ("rate", -0.01), ("unit", "MB"),
    ("eta_s", -1),
])
def test_progress_endpoint_rejects_invalid_optional_metrics(api_client, db_engine, field, value):
    job_id, _, _ = _job(db_engine, status="running")
    response = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/progress", headers=headers,
        json={"worker_id": "worker-1", "progress": 1, field: value},
    )
    assert response.status_code == 422


def test_progress_for_inactive_job_is_ignored_and_requests_cancel(api_client, db_engine):
    job_id, _, _ = _job(db_engine, status="running")
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE jobs SET status = 'succeeded', progress = 100 WHERE id = :id"), {"id": job_id})

    response = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/progress", headers=headers,
        json={"worker_id": "worker-1", "progress": 25, "done": 0.25, "rate": 2, "unit": "x"},
    )

    assert response.status_code == 200
    assert response.json() == {"cancel": True}
    assert _row(db_engine, "jobs", "id", job_id)["progress"] == 100
    with db_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT count(*) FROM job_progress WHERE job_id = :id"), {"id": job_id},
        ).scalar_one()
    assert stored == 0


def test_asset_result_rejects_invalid_rate_unit(api_client, db_engine):
    job_id, _, _ = _job(db_engine, status="running")
    response = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/result", headers=headers,
        json={"worker_id": "worker-1", "outcome": "result", "output": "success", "rate_unit": "MB"},
    )
    assert response.status_code == 422


def test_asset_result_persists_report_and_rate_fields(api_client, db_engine):
    job_id, _, asset_ids = _batch_job(db_engine, status="running")
    first_asset, second_asset = sorted(asset_ids)
    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE job_assets SET report = CAST(:report AS jsonb), rate = :rate, rate_unit = :unit "
                 "WHERE job_id = :job_id AND asset_id = :asset_id"),
            {"job_id": job_id, "asset_id": second_asset, "report": '{"keep": true}', "rate": 4.5, "unit": "x"},
        )

    first = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/assets/{first_asset}/result", headers=headers,
        json={"worker_id": "worker-1", "outcome": "result", "output": "success",
              "rate": 8.5, "rate_unit": "MB/s", "report": {"checks": ["ok"]}},
    )
    assert first.status_code == 200
    with db_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT report, rate, rate_unit FROM job_assets WHERE job_id = :job_id AND asset_id = :asset_id"),
            {"job_id": job_id, "asset_id": first_asset},
        ).mappings().one()
    assert dict(stored) == {"report": {"checks": ["ok"]}, "rate": 8.5, "rate_unit": "MB/s"}

    second = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/assets/{second_asset}/result", headers=headers,
        json={"worker_id": "worker-1", "outcome": "result", "output": "success"},
    )
    assert second.status_code == 200
    with db_engine.connect() as connection:
        stored = connection.execute(
            text("SELECT report, rate, rate_unit FROM job_assets WHERE job_id = :job_id AND asset_id = :asset_id"),
            {"job_id": job_id, "asset_id": second_asset},
        ).mappings().one()
    assert dict(stored) == {"report": {"keep": True}, "rate": 4.5, "rate_unit": "x"}



def _add_worker_media_mapping(db_engine, platform="Linux"):
    with db_engine.begin() as connection:
        connection.execute(text("UPDATE workers SET platform = :platform WHERE id = 'worker-1'"), {"platform": platform})
        connection.execute(
            text(
                "INSERT INTO worker_path_mappings (worker_id, share, share_key, local, position) "
                "VALUES ('worker-1', :share, :share_key, '/mnt/media', 0)"
            ),
            {"share": r"\\srv\media", "share_key": r"\\srv\media".casefold()},
        )


def test_asset_result_translates_worker_path_to_unc(api_client, db_engine):
    job_id, _, asset_id = _job(db_engine, status="running")
    _add_worker_media_mapping(db_engine)

    response = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/assets/{asset_id}/result", headers=headers,
        json={
            "worker_id": "worker-1", "outcome": "result", "output": "success",
            "asset_path": "/mnt/media/out/a.mxf",
        },
    )

    assert response.status_code == 200
    asset = _row(db_engine, "assets", "id", asset_id)
    assert asset["metadata"]["path"] == r"\\srv\media\out\a.mxf"
    assert asset["locality_worker_id"] is None


def test_job_result_translates_spawned_path_to_unc(api_client, db_engine):
    job_id, workflow_id, _ = _job(db_engine, status="running")
    _add_worker_media_mapping(db_engine)

    response = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/result", headers=headers,
        json={
            "worker_id": "worker-1", "outcome": "result", "output": "success",
            "spawned": [{"path": "/mnt/media/out/child.mxf", "output": "success"}],
        },
    )

    assert response.status_code == 200
    with db_engine.connect() as connection:
        asset = connection.execute(
            text("SELECT metadata, locality_worker_id FROM assets WHERE workflow_id = :workflow_id "
                 "AND parent_asset_id IS NOT NULL"),
            {"workflow_id": workflow_id},
        ).mappings().one()
    assert asset["metadata"]["path"] == r"\\srv\media\out\child.mxf"
    assert asset["locality_worker_id"] is None


def test_windows_worker_result_path_is_not_translated(api_client, db_engine):
    job_id, _, asset_id = _job(db_engine, status="running")
    _add_worker_media_mapping(db_engine, "Windows")

    response = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/assets/{asset_id}/result", headers=headers,
        json={
            "worker_id": "worker-1", "outcome": "result", "output": "success",
            "asset_path": "/mnt/media/out/a.mxf",
        },
    )

    assert response.status_code == 200
    asset = _row(db_engine, "assets", "id", asset_id)
    assert asset["metadata"]["path"] == "/mnt/media/out/a.mxf"
    assert asset["locality_worker_id"] == "worker-1"

def test_result_endpoint(api_client, db_engine):
    job_id, _, _ = _job(db_engine, status="running")
    payload = {"worker_id": "worker-1", "outcome": "result", "output": "success", "log": ["done"]}
    accepted = api_client.post(f"/api/v1/worker/jobs/{job_id}/result", headers=headers, json=payload)
    late = api_client.post(f"/api/v1/worker/jobs/{job_id}/result", headers=headers, json=payload)
    assert accepted.status_code == 200
    assert accepted.json() == {"accepted": True}
    assert late.status_code == 200
    assert late.json() == {"accepted": False}

    foreign_job, _, _ = _job(db_engine, status="running")
    _worker(db_engine, "worker-2")
    foreign = api_client.post(f"/api/v1/worker/jobs/{foreign_job}/result", headers=_headers("worker-2"),
                              json={**payload, "worker_id": "worker-2"})
    missing = api_client.post("/api/v1/worker/jobs/missing/result", headers=headers, json=payload)
    assert foreign.status_code == 403
    assert missing.status_code == 404


def test_asset_result_endpoint_completes_batch_one_asset_at_a_time(api_client, db_engine):
    job_id, _, asset_ids = _batch_job(db_engine, status="running")
    first_asset, second_asset = sorted(asset_ids)
    payload = {"worker_id": "worker-1", "outcome": "result", "output": "success", "log": ["done"]}
    route = f"/api/v1/worker/jobs/{job_id}/assets/{first_asset}/result"

    first = api_client.post(route, headers=headers, json=payload)
    assert first.status_code == 200
    assert first.json() == {"accepted": True}
    assert _row(db_engine, "jobs", "id", job_id)["status"] == "running"
    assert _row(db_engine, "jobs", "id", job_id)["progress"] == 50

    duplicate = api_client.post(route, headers=headers, json=payload)
    assert duplicate.status_code == 200
    assert duplicate.json() == {"accepted": False}
    assert _row(db_engine, "jobs", "id", job_id)["status"] == "running"

    second = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/assets/{second_asset}/result", headers=headers, json=payload
    )
    assert second.status_code == 200
    assert second.json() == {"accepted": True}
    assert _row(db_engine, "jobs", "id", job_id)["status"] == "succeeded"


def test_asset_result_endpoint_rejects_foreign_worker_and_asset(api_client, db_engine):
    job_id, _, asset_ids = _batch_job(db_engine, status="running")
    _worker(db_engine, "worker-2")
    payload = {"worker_id": "worker-2", "outcome": "result", "output": "success"}
    foreign_worker = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/assets/{asset_ids[0]}/result", headers=_headers("worker-2"), json=payload
    )
    assert foreign_worker.status_code == 403
    assert foreign_worker.json() == {"detail": "Job gehört einem anderen Worker"}

    foreign_asset = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/assets/not-in-job/result",
        headers=headers, json={**payload, "worker_id": "worker-1"},
    )
    assert foreign_asset.status_code == 404
    assert foreign_asset.json() == {"detail": "Job nicht gefunden"}

    missing_job = api_client.post(
        f"/api/v1/worker/jobs/missing/assets/{asset_ids[0]}/result",
        headers=headers, json={**payload, "worker_id": "worker-1"},
    )
    assert missing_job.status_code == 404
    assert missing_job.json() == {"detail": "Job nicht gefunden"}


def test_asset_result_rejects_foreign_worker_after_job_finished(api_client, db_engine):
    job_id, _, asset_id = _job(db_engine, status="running")
    _worker(db_engine, "worker-2")
    result_url = f"/api/v1/worker/jobs/{job_id}/assets/{asset_id}/result"
    accepted = api_client.post(
        result_url, headers=headers,
        json={"worker_id": "worker-1", "outcome": "result", "output": "success"},
    )
    assert accepted.status_code == 200
    assert accepted.json() == {"accepted": True}

    foreign = api_client.post(
        result_url, headers=_headers("worker-2"),
        json={"worker_id": "worker-2", "outcome": "result", "output": "success"},
    )
    assert foreign.status_code == 403
    assert foreign.json() == {"detail": "Job gehört einem anderen Worker"}


def test_result_validation(api_client, db_engine):
    _worker(db_engine)
    response = api_client.post("/api/v1/worker/jobs/job-1/result", headers=headers, json={
        "worker_id": "worker-1", "outcome": "invalid",
    })
    assert response.status_code == 422
