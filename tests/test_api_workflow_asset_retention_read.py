"""Workflow asset-retention reads preserve the saved setting and access rules."""

from sqlalchemy import text

from auth_helpers import create_test_user, sign_in
from api_workflow_helpers import api_client


def test_asset_retention_is_returned_from_saved_workflows(api_client, db_engine, locked_workflow):
    standard = api_client.post("/api/v1/workflows", json={"name": "Frist Standard"})
    assert standard.status_code == 201
    assert standard.json()["asset_retention"] == {"mode": "default", "days": None}

    custom = api_client.post(
        "/api/v1/workflows",
        json={"name": "Frist Eigen", "asset_retention": {"mode": "days", "days": 12}},
    )
    assert custom.status_code == 201
    assert custom.json()["asset_retention"] == {"mode": "days", "days": 12}

    _, custom_workflow, headers = locked_workflow(workflow=custom.json())
    updated = api_client.put(
        f"/api/v1/workflows/{custom_workflow['id']}",
        json={"name": custom_workflow["name"], "asset_retention": {"mode": "days", "days": 21}},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["asset_retention"] == {"mode": "days", "days": 21}

    unlimited = api_client.post(
        "/api/v1/workflows",
        json={"name": "Frist Unbegrenzt", "asset_retention": {"mode": "unlimited"}},
    )
    assert unlimited.status_code == 201
    assert unlimited.json()["asset_retention"] == {"mode": "unlimited", "days": None}

    with db_engine.begin() as connection:
        connection.execute(
            text("UPDATE workflows SET asset_retention_days = 23 WHERE id = :id"),
            {"id": custom_workflow["id"]},
        )

    listed = {item["id"]: item for item in api_client.get("/api/v1/workflows").json()}
    assert listed[standard.json()["id"]]["asset_retention"] == {"mode": "default", "days": None}
    assert listed[custom_workflow["id"]]["asset_retention"] == {"mode": "days", "days": 23}
    assert listed[unlimited.json()["id"]]["asset_retention"] == {"mode": "unlimited", "days": None}

    for workflow_id, expected in (
        (standard.json()["id"], {"mode": "default", "days": None}),
        (custom_workflow["id"], {"mode": "days", "days": 23}),
        (unlimited.json()["id"], {"mode": "unlimited", "days": None}),
    ):
        response = api_client.get(f"/api/v1/workflows/{workflow_id}")
        assert response.status_code == 200
        assert response.json()["asset_retention"] == expected


def test_asset_retention_reads_keep_workflow_visibility(api_client, db_engine):
    visible = api_client.post("/api/v1/workflows", json={"name": "Sichtbar"}).json()
    hidden = api_client.post("/api/v1/workflows", json={"name": "Nicht sichtbar"}).json()
    with db_engine.begin() as connection:
        member = create_test_user(connection, "retention-reader@test.local")
        connection.execute(
            text(
                "INSERT INTO object_shares (object_type, object_id, user_id, access) "
                "VALUES ('workflow', :workflow_id, :user_id, 'view')"
            ),
            {"workflow_id": visible["id"], "user_id": member.id},
        )

    sign_in(api_client.app, member)
    listed = api_client.get("/api/v1/workflows")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [visible["id"]]
    assert api_client.get(f"/api/v1/workflows/{visible['id']}").status_code == 200
    assert api_client.get(f"/api/v1/workflows/{hidden['id']}").status_code == 404
