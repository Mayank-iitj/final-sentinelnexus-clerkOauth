from __future__ import annotations

import asyncio

import pytest

from app.db.database import get_db_handle
from app.db.mongo import mongo_manager
from app.db.realtime import realtime_bus
from app.db.repositories import insert_doc
from app.models.user import User


def test_mongo_health_and_partial_oauth_index(client):
    h = client.get("/health")
    assert h.status_code == 200
    hbody = h.json()
    assert hbody["db"] == "ok"
    assert hbody["db_backend"] == "mongodb"

    st = client.get("/api/v1/security/db-status")
    assert st.status_code == 200
    assert st.json()["mongodb"]["connected"] is True

    # Verify multiple users with oauth_provider=None do not collide on uq_user_oauth
    db = get_db_handle()
    u1 = insert_doc(db, "users", User(email="u_null1@example.com", username="u_null1", hashed_password="!"))
    u2 = insert_doc(db, "users", User(email="u_null2@example.com", username="u_null2", hashed_password="!"))
    assert u1.id != u2.id


def test_mongo_end_to_end_workflows(client):
    # Create project -> Run scan -> Verify alert -> Dashboard stats -> Governance -> Trust -> PayU
    proj = client.post("/api/v1/projects", json={"name": "Mongo Test Repo", "description": "MongoDB migration verification"})
    assert proj.status_code == 201
    pid = proj.json()["project_id"]

    scan = client.post(
        "/api/v1/scans",
        json={
            "target": "app.py",
            "scan_type": "code",
            "project_id": pid,
            "content": "password = 'ProdCredential987654321'\nresult = eval(user_input)\n",
        },
    )
    assert scan.status_code == 200
    sbody = scan.json()
    assert sbody["finding_count"] >= 1

    notif = client.get("/api/v1/notifications/count")
    assert notif.status_code == 200
    assert notif.json()["unread"] >= 1

    dash = client.get("/api/v1/dashboard/stats")
    assert dash.status_code == 200
    assert dash.json()["total_scans"] >= 1
    assert dash.json()["active_projects"] >= 1

    asset = client.post("/api/v1/governance/assets", json={"name": "Llama3-Prod", "asset_type": "model", "provider": "internal"})
    assert asset.status_code == 200
    trail = client.get("/api/v1/governance/audit-trail")
    assert trail.status_code == 200 and len(trail.json()) >= 1

    trust = client.get("/api/v1/trust/score")
    assert trust.status_code == 200 and "trust_score" in trust.json()
    twin = client.get("/api/v1/trust/digital-twin")
    assert twin.status_code == 200 and len(twin.json()["nodes"]) >= 1

    pay = client.post("/api/v1/payments/payu/hash?amount=29.0&productinfo=pro")
    assert pay.status_code == 200
    assert pay.json()["txnid"]


@pytest.mark.asyncio
async def test_realtime_mongo_bus_delivers_live_events():
    received = []

    async def _consume():
        async for ev in realtime_bus.subscribe("rt-user-1"):
            received.append(ev)
            if ev["event"] == "new_alerts":
                break

    task = asyncio.create_task(_consume())
    await asyncio.sleep(0.02)
    realtime_bus.publish("new_alerts", user_id="rt-user-1", collection="alerts", data={"unread": 3})
    await asyncio.wait_for(task, timeout=2.0)

    assert any(e["event"] == "new_alerts" and e["data"]["unread"] == 3 for e in received)
    assert mongo_manager.ping() is True
