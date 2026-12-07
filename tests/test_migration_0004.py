"""Tests for workflow control migration and read models."""

from datetime import datetime, timezone

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, text

from auth_helpers import sign_in
from marathon.server.app import create_app
from marathon.server.db.engine import migrations_dir
from records import insert_records


fixed_now = datetime(2025, 1, 2, 3, 4, 5, tzinfo=timezone.utc)


def _alembic_config(connection):
    config = Config()
    config.set_main_option("script_location", str(migrations_dir))
    config.attributes["connection"] = connection
    return config


def test_workflow_control_defaults_and_cancelled_asset(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-control', 'Control')"))
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status) "
            "VALUES ('asset-cancelled', 'wf-control', 'Cancelled', 'cancelled')"
        ))
        defaults = connection.execute(text(
            "SELECT paused, counters_since FROM workflows WHERE id = 'wf-control'"
        )).mappings().one()

    assert defaults["paused"] is False
    assert defaults["counters_since"] is None
    assert {column["name"] for column in inspect(db_engine).get_columns("workflows")} >= {
        "paused", "counters_since"
    }


def test_workflow_read_model_includes_pause_and_cancelled_count(api_client):
    response = api_client.get("/api/v1/workflows")

    assert response.status_code == 200
    workflows = response.json()
    assert workflows
    assert all(workflow["paused"] is False for workflow in workflows)
    assert all(workflow["asset_counts"]["cancelled"] == 0 for workflow in workflows)
    detail = api_client.get("/api/v1/workflows/wf-a")
    assert detail.status_code == 200
    assert detail.json()["paused"] is False


def test_assets_can_be_filtered_by_cancelled_status(api_client, db_engine):
    with db_engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status) "
            "VALUES ('asset-cancelled', 'wf-a', 'Cancelled', 'cancelled')"
        ))

    response = api_client.get("/api/v1/assets", params={"status": "cancelled"})

    assert response.status_code == 200
    assert [asset["id"] for asset in response.json()] == ["asset-cancelled"]


def test_downgrade_restores_cancelled_assets_as_failed(db_engine):
    with db_engine.begin() as connection:
        connection.execute(text("INSERT INTO workflows (id, name) VALUES ('wf-downgrade', 'Downgrade')"))
        connection.execute(text(
            "INSERT INTO assets (id, workflow_id, name, status) "
            "VALUES ('asset-downgrade', 'wf-downgrade', 'Downgrade', 'cancelled')"
        ))
        command.downgrade(_alembic_config(connection), "0003")

    with db_engine.connect() as connection:
        assert connection.execute(text(
            "SELECT status FROM assets WHERE id = 'asset-downgrade'"
        )).scalar_one() == "failed"
    workflow_columns = {column["name"] for column in inspect(db_engine).get_columns("workflows")}
    assert "paused" not in workflow_columns
    assert "counters_since" not in workflow_columns


@pytest.fixture
def api_client(db_engine, tmp_path):
    insert_records(db_engine, fixed_now)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    app = create_app(static_dir=tmp_path, engine=db_engine)
    sign_in(app)
    with TestClient(app) as client:
        yield client
