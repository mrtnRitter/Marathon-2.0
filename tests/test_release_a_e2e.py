"""End-to-end coverage for the Release A proxy-renditions workflow."""

# IMPORTS
from datetime import datetime, timezone
from pathlib import Path
import sys
from threading import Event
from time import monotonic

from fastapi.testclient import TestClient
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from auth_helpers import create_users, edit_lock_headers, sign_in
from marathon.modules import catalog_module
from marathon.modules._job import ModuleJob, ModuleResult, RetryableError
from marathon.server.app import create_app
from marathon.server.config import EngineConfig
from marathon.server.engine.tick import run_engine_tick
from marathon.worker.runtime import worker_capabilities


# CONFIG
worker_id = "server-worker"
worker_token = "release-a-e2e-token"
worker_headers = {"Authorization": f"Bearer {worker_token}"}
engine_config = EngineConfig(
    tick_interval_s=0.1,
    poll_timeout_s=0.01,
    worker_timeout_s=60,
    pickup_timeout_s=5,
    max_attempts=1,
)
standard_renditions = [
    {"id": "r_10mbit", "name": "10 Mbit"},
    {"id": "r_5mbit", "name": "5 Mbit"},
    {"id": "r_1_5mbit", "name": "1.5 Mbit VBR"},
]


# FUNC
def _module(module_id: str, type_id: str, settings: dict | None = None) -> dict:
    return {
        "id": module_id,
        "type_id": type_id,
        "name": module_id,
        "position": {"x": 0, "y": 0},
        "settings": settings or {},
    }


def _connection(source: str, output: str, target: str) -> dict:
    return {"source_module_id": source, "source_output_id": output, "target_module_id": target}


def _path_ref(path: Path) -> dict[str, str]:
    return {"location": "local", "worker_id": worker_id, "path": str(path)}


def _transcode_settings(output_root: Path, renditions: list[dict]) -> dict:
    return {
        "renditions": [row | {"target": _path_ref(output_root / "{collection}"),
                              "name_pattern": "{name}_{ausgang}"} for row in renditions],
        "encoder": "CPU",
    }


def _create_profile_renditions(client: TestClient) -> list[dict]:
    """Create the saved profiles referenced by a test workflow."""
    values = {
        "container": "MP4", "faststart": True, "metadata": False,
        "video": {"enabled": True, "codec": "H.264", "frame": "Fest", "width": 1920, "height": 1080,
                  "rate_control": "Variable Bitrate", "bit_depth": "8 Bit", "color": "BT.709",
                  "scan": "Progressiv", "fit": "Einpassen", "fallback_fps": "25", "bitrate": "10M",
                  "maxrate": "10.5M", "bufsize": "20M", "cpu_preset": "medium",
                  "nvenc_preset": "p5", "nvenc_tune": "hq"},
        "timecode": {"mode": "Wie Quelle"},
        "audio": {"enabled": True, "codec": "AAC", "bitrate": "320k", "sample_rate": "48000",
                  "layout": "Stereo", "tracks": 1, "mix": "Erste Kanäle"},
    }
    renditions = []
    for rendition in standard_renditions:
        created = client.post("/api/v1/profiles", json={
            "module_type_id": "transcode", "kind": "transcode",
            "name": f"Proxy {rendition['name']}", "values": values,
        })
        assert created.status_code == 201, created.text
        renditions.append({**rendition, "profile": {"id": created.json()["id"], "revision": 1}})
    return renditions


def _create_fake_tools(tools_dir: Path) -> None:
    tools_dir.mkdir()
    ffprobe = tools_dir / "ffprobe"
    ffprobe.write_text(
        f"#!{sys.executable}\n"
        "import json\n"
        "print(json.dumps({'streams': ["
        "{'codec_type': 'video', 'width': 1280, 'height': 720, 'sample_aspect_ratio': '1:1', 'duration': '2'},"
        "{'codec_type': 'audio', 'channels': 2, 'channel_layout': 'stereo'}], 'format': {'duration': '2'}}))\n",
        encoding="utf-8",
    )
    ffmpeg = tools_dir / "ffmpeg"
    ffmpeg.write_text(
        f"#!{sys.executable}\n"
        "from pathlib import Path\n"
        "import sys\n"
        "parts = [Path(arg) for arg in sys.argv[1:] if arg.endswith('.part')]\n"
        "for part in parts: part.write_bytes(b'proxy data')\n"
        "print('out_time_ms=1000\\nprogress=end', flush=True)\n",
        encoding="utf-8",
    )
    ffprobe.chmod(0o755)
    ffmpeg.chmod(0o755)


def _app_client(db_engine):
    with db_engine.begin() as connection:
        users = create_users(connection, "admin", "editor", email_domain="release-a.local")
    app = create_app(
        engine=db_engine,
        worker_token=worker_token,
        engine_config=engine_config,
        sync_catalog=True,
    )
    sign_in(app, users["admin"])
    client = TestClient(app)
    client.__enter__()
    registered = client.post(
        "/api/v1/worker/register",
        headers=worker_headers,
        json={
            "worker_id": worker_id,
            "name": "Release A E2E",
            "client_version": "test",
            "capabilities": worker_capabilities(),
            "protocol": 3,
        },
    )
    assert registered.status_code == 200, registered.text
    started = client.post(f"/api/v1/workers/{worker_id}/start")
    assert started.status_code == 200, started.text
    return app, client, users


def _save_workflow(client: TestClient, name: str, modules: list[dict], connections: list[dict]) -> str:
    response = client.post("/api/v1/workflows", json={"name": name})
    assert response.status_code == 201, response.text
    workflow = response.json()
    saved = client.put(
        f"/api/v1/workflows/{workflow['id']}/graph",
        json={"base_version": workflow["version"], "modules": modules, "connections": connections},
        headers=edit_lock_headers(client, "workflow", workflow["id"]),
    )
    assert saved.status_code == 200, saved.text
    activated = client.put(
        f"/api/v1/workflows/{workflow['id']}/active", json={"active": True}
    )
    assert activated.status_code == 200, activated.text
    return workflow["id"]


def _insert_master(db_engine, workflow_id: str, source: Path) -> str:
    asset_id = f"master-{source.parent.name}"
    statement = text(
        "INSERT INTO assets (id, workflow_id, name, status, current_module_id, metadata, list_position) "
        "VALUES (:id, :workflow_id, :name, 'pending', NULL, :metadata, 1)"
    ).bindparams(bindparam("metadata", type_=JSONB))
    with db_engine.begin() as connection:
        connection.execute(statement, {
            "id": asset_id,
            "workflow_id": workflow_id,
            "name": source.name,
            "metadata": {"path": str(source)},
        })
    return asset_id


def _rows(db_engine, workflow_id: str) -> list[dict]:
    with db_engine.connect() as connection:
        return [dict(row) for row in connection.execute(
            text(
                "SELECT id, name, status, current_module_id, metadata, parent_asset_id, "
                "origin_module_id, origin_output_id FROM assets WHERE workflow_id = :workflow_id ORDER BY id"
            ),
            {"workflow_id": workflow_id},
        ).mappings()]


def _run_worker_job(client: TestClient, job: dict, tools_dir: Path) -> None:
    job_id = job["job_id"]
    started = client.post(
        f"/api/v1/worker/jobs/{job_id}/start", headers=worker_headers, json={"worker_id": worker_id}
    )
    assert started.status_code == 200, started.text
    module = catalog_module(job["type_id"])
    assert module is not None
    for asset in job["assets"]:
        try:
            result = module.run(ModuleJob(
                asset["path"], job["settings"], Event(), lambda _name: tools_dir, asset["metadata"]
            ))
            assert isinstance(result, ModuleResult)
            payload = {
                "worker_id": worker_id,
                "outcome": "result",
                "output": result.output,
                "log": list(result.log),
                "asset_path": result.asset_path,
                "spawned": [
                    {
                        "path": spawned.path,
                        "output": spawned.output,
                        "log": list(spawned.log),
                        **({"metadata": dict(spawned.metadata)} if spawned.metadata is not None else {}),
                    }
                    for spawned in result.spawned
                ],
            }
            if result.metadata is not None:
                payload["metadata"] = dict(result.metadata)
        except RetryableError as error:
            payload = {"worker_id": worker_id, "outcome": "error", "error": str(error), "retry": True}
        except Exception as error:  # Match the worker's module-exception result contract.
            payload = {"worker_id": worker_id, "outcome": "error", "error": str(error)}
        response = client.post(
            f"/api/v1/worker/jobs/{job_id}/assets/{asset['id']}/result",
            headers=worker_headers,
            json=payload,
        )
        assert response.status_code == 200, response.text
        assert response.json() == {"accepted": True}


def _drive_workflow(db_engine, client: TestClient, workflow_id: str, tools_dir: Path) -> list[dict]:
    deadline = monotonic() + 20
    while monotonic() < deadline:
        run_engine_tick(db_engine, datetime.now(timezone.utc), engine_config)
        polled = client.post(
            "/api/v1/worker/poll",
            headers=worker_headers,
            json={"worker_id": worker_id, "running": [], "available": True, "availability_revision": 0},
        )
        assert polled.status_code == 200, polled.text
        for job in polled.json().get("jobs", []):
            _run_worker_job(client, job, tools_dir)
        rows = _rows(db_engine, workflow_id)
        with db_engine.connect() as connection:
            active_jobs = connection.execute(text(
                "SELECT count(*) FROM jobs WHERE workflow_id = :workflow_id "
                "AND status IN ('assigned', 'running', 'cancelling')"
            ), {"workflow_id": workflow_id}).scalar_one()
        if rows and active_jobs == 0 and all(row["status"] in {"done", "failed", "cancelled"} for row in rows):
            return rows
    raise AssertionError(f"Workflow {workflow_id} nach 20 Sekunden nicht abgeschlossen: {_rows(db_engine, workflow_id)}")


def _create_workflow_graph(output_root: Path, move_targets: dict[str, Path], renditions: list[dict]) -> tuple[list[dict], list[dict]]:
    modules = [
        _module("metadata", "set_metadata", {"entries": [{"key": "collection", "value": "archiv"}]}),
        _module("transcode", "transcode", _transcode_settings(output_root, renditions)),
        _module("collect", "collect"),
        _module("delete", "delete", {"allowed_root": _path_ref(output_root.parent)}),
    ]
    connections = [
        _connection("metadata", "success", "transcode"),
        _connection("transcode", "original", "collect"),
        _connection("collect", "success", "delete"),
    ]
    for rendition in renditions:
        module_id = f"move_{rendition['id']}"
        modules.append(_module(module_id, "move", {"target": _path_ref(move_targets[rendition["id"]])}))
        connections.append(_connection("transcode", rendition["id"], module_id))
    return modules, connections


def _graph_module(client: TestClient, workflow_id: str, module_id: str) -> dict:
    response = client.get(f"/api/v1/workflows/{workflow_id}/graph")
    assert response.status_code == 200, response.text
    return next(module for module in response.json()["modules"] if module["id"] == module_id)


def _create_proxy_workflow(db_engine, client, tmp_path: Path, *, occupied_rendition: str | None = None):
    source_dir = tmp_path / "ingest"
    output_root = tmp_path / "output"
    source_dir.mkdir()
    output_root.mkdir()
    targets = {row["id"]: tmp_path / f"target-{row['id']}" for row in standard_renditions}
    for target in targets.values():
        target.mkdir()
    source = source_dir / "master.mov"
    source.write_bytes(b"master source")
    if occupied_rendition is not None:
        (targets[occupied_rendition] / f"master_{next(r['name'] for r in standard_renditions if r['id'] == occupied_rendition)}.mp4").write_bytes(b"occupied")
    renditions = _create_profile_renditions(client)
    modules, connections = _create_workflow_graph(output_root, targets, renditions)
    workflow_id = _save_workflow(client, f"Release A {tmp_path.name}", modules, connections)
    master_id = _insert_master(db_engine, workflow_id, source)
    tools_dir = tmp_path / "tools"
    _create_fake_tools(tools_dir)
    rows = _drive_workflow(db_engine, client, workflow_id, tools_dir)
    return workflow_id, master_id, source, output_root, targets, rows, renditions


def _close_client(client: TestClient) -> None:
    client.__exit__(None, None, None)


# TESTS
def test_release_a_proxy_renditions_move_collect_delete_end_to_end(db_engine, tmp_path):
    app, client, _users = _app_client(db_engine)
    try:
        workflow_id, master_id, source, output_root, targets, rows, renditions = _create_proxy_workflow(
            db_engine, client, tmp_path
        )
        master = next(row for row in rows if row["id"] == master_id)
        proxies = [row for row in rows if row["parent_asset_id"] == master_id]
        assert master["status"] == "done"
        assert master["metadata"]["collection"] == "archiv"
        assert len(proxies) == 3
        assert {row["metadata"]["ausgang"] for row in proxies} == {row["name"] for row in renditions}
        assert all(row["status"] == "done" for row in proxies)
        assert all(row["metadata"]["collection"] == "archiv" for row in proxies)
        for proxy in proxies:
            rendition = next(row for row in renditions if row["name"] == proxy["metadata"]["ausgang"])
            expected_path = targets[rendition["id"]] / f"master_{rendition['name']}.mp4"
            assert proxy["metadata"]["path"] == str(expected_path)
            assert expected_path.read_bytes() == b"proxy data"
        assert not source.exists()
        assert not list(output_root.rglob("*.part"))
        transcode_graph = _graph_module(client, workflow_id, "transcode")
        assert transcode_graph["counters"]["outputs"] == {row["id"]: 1 for row in renditions}
        with db_engine.connect() as connection:
            history = connection.execute(text(
                "SELECT text FROM asset_history WHERE asset_id = :asset_id ORDER BY id"
            ), {"asset_id": master_id}).scalars().all()
        assert "Metadatum „collection“: – → archiv" in history
    finally:
        _close_client(client)


def test_release_a_failed_proxy_move_routes_collect_error_and_keeps_master(db_engine, tmp_path):
    app, client, _users = _app_client(db_engine)
    try:
        failed_rendition = "r_5mbit"
        workflow_id, master_id, source, output_root, targets, rows, renditions = _create_proxy_workflow(
            db_engine, client, tmp_path, occupied_rendition=failed_rendition
        )
        master = next(row for row in rows if row["id"] == master_id)
        assert source.exists()
        assert master["status"] == "failed"
        failed_proxy = next(row for row in rows if row["metadata"].get("ausgang") == "5 Mbit")
        assert failed_proxy["status"] == "failed"
        assert (targets[failed_rendition] / "master_5 Mbit.mp4").read_bytes() == b"occupied"
        with db_engine.connect() as connection:
            collect_output = connection.execute(text(
                "SELECT ja.output_id FROM job_assets AS ja JOIN jobs AS j ON j.id = ja.job_id "
                "WHERE j.workflow_id = :workflow_id AND j.module_id = 'collect' ORDER BY j.created_at DESC LIMIT 1"
            ), {"workflow_id": workflow_id}).scalar_one()
        assert collect_output == "error"
        assert not list(output_root.rglob("*.part"))
    finally:
        _close_client(client)


def test_release_a_locked_transcode_preset_and_revision_warning(db_engine, tmp_path):
    app, client, users = _app_client(db_engine)
    try:
        output_root = tmp_path / "preset-output"
        renditions = _create_profile_renditions(client)
        for rendition in renditions:
            shared_profile = client.put(
                f"/api/v1/access/profile/{rendition['profile']['id']}/shares",
                json={"shares": [{"user_id": users["editor"].id, "access": "use"}]},
            )
            assert shared_profile.status_code == 200, shared_profile.text
        settings = _transcode_settings(output_root, renditions)
        created = client.post("/api/v1/presets", json={
            "name": "Gesperrter Transcode",
            "module_type_id": "transcode",
            "settings": settings,
            "locked_keys": ["encoder"],
        })
        assert created.status_code == 201, created.text
        preset = created.json()
        assert preset["settings"]["encoder"] == "CPU"
        assert preset["locked_keys"] == ["encoder"]
        shared = client.put(f"/api/v1/access/preset/{preset['id']}/shares", json={
            "shares": [{"user_id": users["editor"].id, "access": "use"}],
        })
        assert shared.status_code == 200, shared.text

        sign_in(app, users["editor"])
        workflow_response = client.post("/api/v1/workflows", json={"name": "Preset E2E"})
        assert workflow_response.status_code == 201, workflow_response.text
        workflow = workflow_response.json()
        workflow_settings = {
            **settings,
            "encoder": "Automatisch",
            "_preset": {"id": preset["id"], "revision": preset["revision"]},
        }
        saved = client.put(
            f"/api/v1/workflows/{workflow['id']}/graph",
            json={
                "base_version": workflow["version"],
                "modules": [_module("transcode", "transcode", workflow_settings)],
                "connections": [],
            },
            headers=edit_lock_headers(client, "workflow", workflow["id"]),
        )
        assert saved.status_code == 200, saved.text
        saved_module = next(row for row in saved.json()["modules"] if row["id"] == "transcode")
        assert saved_module["settings"]["encoder"] == "CPU"

        sign_in(app, users["admin"])
        updated_settings = {**settings, "encoder": "Automatisch"}
        updated = client.put(f"/api/v1/presets/{preset['id']}", json={
            "name": preset["name"],
            "description": preset["description"],
            "settings": updated_settings,
            "locked_keys": ["encoder"],
            "hidden_keys": [],
        })
        assert updated.status_code == 200, updated.text
        graph = client.get(f"/api/v1/workflows/{workflow['id']}/graph")
        assert graph.status_code == 200, graph.text
        module = next(row for row in graph.json()["modules"] if row["id"] == "transcode")
        assert module["settings"]["encoder"] == "CPU"
        assert module["preset"]["revision"] == preset["revision"]
        assert module["preset"]["current_revision"] > module["preset"]["revision"]
    finally:
        _close_client(client)
