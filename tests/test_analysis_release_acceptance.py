"""End-to-end release acceptance for analysis results and asset retention."""

# IMPORTS
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from api_worker_helpers import _worker, api_client, headers
from engine_helpers import NOW, _connection, _module
from marathon.modules.watchfolder.scan import FileStat
from marathon.server.db.watch_writes import apply_scan_page, claim_due_modules, sync_watch_modules
from marathon.server.engine.flow import load_graph
from test_asset_retention_cleanup import NOW as RETENTION_NOW
from test_asset_retention_cleanup import _asset as _retention_asset
from test_asset_retention_cleanup import cleanup_expired_assets
from test_engine_result_metadata import _workflow as _analysis_workflow
from test_watch_writes import insert_watch_workflow


# FUNC
def _seed_watch_asset(db_engine, workflow_id, asset_id, source_path, file_stat, metadata):
    with db_engine.begin() as connection:
        insert_watch_workflow(connection, workflow_id)
        sync_watch_modules(connection, RETENTION_NOW)
        _retention_asset(
            connection,
            asset_id,
            workflow_id,
            finished_at=RETENTION_NOW - timedelta(days=200),
        )
        connection.execute(
            text("UPDATE assets SET metadata = :metadata WHERE id = :asset_id")
            .bindparams(bindparam("metadata", type_=JSONB)),
            {"metadata": metadata, "asset_id": asset_id},
        )
        connection.execute(
            text(
                "INSERT INTO watch_files "
                "(workflow_id, module_id, path, size, mtime_ns, stable_since, asset_id) "
                "VALUES (:workflow_id, 'watch-1', :path, :size, :mtime_ns, :stable_since, :asset_id)"
            ),
            {
                "workflow_id": workflow_id,
                "path": source_path,
                "size": file_stat.size,
                "mtime_ns": file_stat.mtime_ns,
                "stable_since": RETENTION_NOW - timedelta(days=1),
                "asset_id": asset_id,
            },
        )


def _create_polled_job(db_engine, api_client, workflow_id, asset_id, expected_type):
    job_id = f"analysis-release-{uuid4().hex[:12]}"
    with db_engine.begin() as connection:
        graph = load_graph(connection, workflow_id)
        module_id = connection.execute(
            text("SELECT current_module_id FROM assets WHERE id = :asset_id"),
            {"asset_id": asset_id},
        ).scalar_one()
        assert graph.modules[module_id].type_id == expected_type
        connection.execute(
            text(
                "INSERT INTO jobs "
                "(id, workflow_id, module_id, status, worker_id, attempt, type_id, version, "
                "settings, pickup_deadline, created_at) "
                "VALUES (:id, :workflow_id, :module_id, 'assigned', 'worker-1', 1, :type_id, "
                ":version, '{}'::jsonb, :pickup_deadline, :created_at)"
            ),
            {
                "id": job_id,
                "workflow_id": workflow_id,
                "module_id": module_id,
                "type_id": expected_type,
                "version": graph.version,
                "pickup_deadline": NOW + timedelta(seconds=60),
                "created_at": NOW,
            },
        )
        connection.execute(
            text("INSERT INTO job_assets (job_id, asset_id) VALUES (:job_id, :asset_id)"),
            {"job_id": job_id, "asset_id": asset_id},
        )
        connection.execute(
            text("UPDATE assets SET step_status = 'running' WHERE id = :asset_id"),
            {"asset_id": asset_id},
        )

    response = api_client.post(
        "/api/v1/worker/poll",
        headers=headers,
        json={"worker_id": "worker-1", "availability_revision": 0},
    )
    assert response.status_code == 200
    jobs = response.json()["jobs"]
    assert [job["job_id"] for job in jobs] == [job_id]
    assert jobs[0]["type_id"] == expected_type
    return jobs[0]


def _submit_analysis_result(api_client, job_id, asset_id, measurement):
    started = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/start",
        headers=headers,
        json={"worker_id": "worker-1"},
    )
    assert started.status_code == 200
    result = api_client.post(
        f"/api/v1/worker/jobs/{job_id}/assets/{asset_id}/result",
        headers=headers,
        json={
            "worker_id": "worker-1",
            "outcome": "result",
            "output": "measured",
            "metadata": {"analysis": measurement},
        },
    )
    assert result.status_code == 200
    assert result.json() == {"accepted": True}


# TESTS
def test_second_analysis_replaces_finding_in_polled_followup_payload(db_engine, api_client):
    workflow_id = _analysis_workflow(
        db_engine,
        type_id="analyse",
        modules=[
            _module("analysis-first", "analyse", "First analysis"),
            _module("analysis-second", "analyse", "Second analysis"),
            _module("follow-up", "copy", "Follow-up"),
        ],
        connections=[
            _connection("analysis-first", "measured", "analysis-second"),
            _connection("analysis-second", "measured", "follow-up"),
        ],
    )
    asset_id = "analysis-release-asset"
    original_metadata = {"path": "/source.mov", "camera": "A"}
    first_measurement = {"video": {"width": 1920}}
    second_measurement = {"audio": {"tracks": []}}
    _worker(db_engine, skills=["analyse", "copy"])
    with db_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO assets "
                "(id, workflow_id, name, status, current_module_id, step_status, metadata, "
                "list_position, attempts, created_at, updated_at) "
                "VALUES (:id, :workflow_id, :name, 'in_progress', 'analysis-first', 'waiting', "
                ":metadata, 1, 0, :created_at, :updated_at)"
            ).bindparams(bindparam("metadata", type_=JSONB)),
            {
                "id": asset_id,
                "workflow_id": workflow_id,
                "name": "source.mov",
                "metadata": original_metadata,
                "created_at": NOW,
                "updated_at": NOW,
            },
        )

    first_job = _create_polled_job(db_engine, api_client, workflow_id, asset_id, "analyse")
    _submit_analysis_result(api_client, first_job["job_id"], asset_id, first_measurement)
    second_job = _create_polled_job(db_engine, api_client, workflow_id, asset_id, "analyse")
    _submit_analysis_result(api_client, second_job["job_id"], asset_id, second_measurement)

    expected_metadata = {**original_metadata, "analysis": second_measurement}
    followup_job = _create_polled_job(db_engine, api_client, workflow_id, asset_id, "copy")
    delivered_asset = followup_job["assets"][0]
    assert delivered_asset["metadata"] == expected_metadata
    assert "video" not in delivered_asset["metadata"]["analysis"]
    assert delivered_asset["metadata"]["analysis"] == second_measurement


def test_retention_cleanup_keeps_media_bytes_and_does_not_reingest_unchanged_source(
    db_engine, tmp_path
):
    media_file = tmp_path / "retained-source.mxf"
    original_bytes = b"unchanged-media-content"
    media_file.write_bytes(original_bytes)
    media_stat = media_file.stat()
    source_path = str(media_file)
    _worker(db_engine)
    _seed_watch_asset(
        db_engine,
        "retention-watch-workflow",
        "expired-watch-asset",
        source_path,
        FileStat(media_stat.st_size, media_stat.st_mtime_ns),
        {"source_path": source_path, "analysis": {"video": {"width": 1920}}},
    )

    with db_engine.begin() as connection:
        assert cleanup_expired_assets(connection, RETENTION_NOW) == 1
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE id = 'expired-watch-asset'")
        ).scalar_one() == 0
        marker = connection.execute(
            text(
                "SELECT asset_id, retention_purged FROM watch_files "
                "WHERE workflow_id = 'retention-watch-workflow' AND path = :path"
            ),
            {"path": source_path},
        ).one()
        assert marker == (None, True)

        scanned_at = RETENTION_NOW + timedelta(seconds=5)
        claim = claim_due_modules(connection, scanned_at)[0]
        assert apply_scan_page(
            connection,
            claim,
            9201,
            {source_path: FileStat(media_stat.st_size, media_stat.st_mtime_ns)},
            scanned_at,
        ) == 0
        assert connection.execute(
            text("SELECT COUNT(*) FROM assets WHERE workflow_id = 'retention-watch-workflow'")
        ).scalar_one() == 0

    assert media_file.read_bytes() == original_bytes


def test_changed_purged_watch_source_creates_new_asset_without_analysis(db_engine, tmp_path):
    media_file = tmp_path / "changed-source.mxf"
    media_file.write_bytes(b"old-source")
    original_stat = media_file.stat()
    source_path = str(media_file)
    workflow_id = "changed-watch-workflow"
    old_asset_id = "historical-watch-asset"
    _seed_watch_asset(
        db_engine,
        workflow_id,
        old_asset_id,
        source_path,
        FileStat(original_stat.st_size, original_stat.st_mtime_ns),
        {"source_path": source_path, "analysis": {"video": {"width": 1920}}},
    )

    with db_engine.begin() as connection:
        assert cleanup_expired_assets(connection, RETENTION_NOW) == 1
        unchanged_at = RETENTION_NOW + timedelta(seconds=5)
        unchanged_claim = claim_due_modules(connection, unchanged_at)[0]
        assert apply_scan_page(
            connection,
            unchanged_claim,
            9301,
            {source_path: FileStat(original_stat.st_size, original_stat.st_mtime_ns)},
            unchanged_at,
        ) == 0

        media_file.write_bytes(b"changed-source-with-a-different-size")
        changed_stat = media_file.stat()
        changed_at = RETENTION_NOW + timedelta(seconds=10)
        changed_claim = claim_due_modules(connection, changed_at)[0]
        changed_file = FileStat(changed_stat.st_size, changed_stat.st_mtime_ns)
        assert apply_scan_page(
            connection, changed_claim, 9302, {source_path: changed_file}, changed_at
        ) == 0

        stable_at = RETENTION_NOW + timedelta(seconds=15)
        stable_claim = claim_due_modules(connection, stable_at)[0]
        assert apply_scan_page(
            connection, stable_claim, 9303, {source_path: changed_file}, stable_at
        ) == 1
        current_asset_id = connection.execute(
            text("SELECT asset_id FROM watch_files WHERE workflow_id = :workflow_id AND path = :path"),
            {"workflow_id": workflow_id, "path": source_path},
        ).scalar_one()
        current_asset = connection.execute(
            text("SELECT id, metadata FROM assets WHERE id = :asset_id"),
            {"asset_id": current_asset_id},
        ).mappings().one()

    assert current_asset_id != old_asset_id
    assert current_asset["id"] == current_asset_id
    assert "analysis" not in current_asset["metadata"]
    assert current_asset["metadata"]["source_path"] == source_path
