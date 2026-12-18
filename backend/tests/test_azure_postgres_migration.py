from __future__ import annotations

from app.core.config import Settings


def test_azure_postgres_url_normalization():
    # postgres:// -> postgresql+psycopg2:// + sslmode=require for Azure Flexible Server
    azure_raw = "postgres://sentinel_admin:StrongPass123@myserver.postgres.database.azure.com:5432/sentinel_nexus"
    norm = Settings.normalize_database_url(azure_raw, is_production=True)
    assert norm == (
        "postgresql+psycopg2://sentinel_admin:StrongPass123@"
        "myserver.postgres.database.azure.com:5432/sentinel_nexus?sslmode=require"
    )

    # Preserve existing sslmode if already specified
    with_ssl = "postgresql://user:pass@myserver.postgres.database.azure.com:5432/db?sslmode=verify-full"
    assert Settings.normalize_database_url(with_ssl, is_production=True) == (
        "postgresql+psycopg2://user:pass@myserver.postgres.database.azure.com:5432/db?sslmode=verify-full"
    )

    # Quoted URL and unresolved template placeholder handling
    assert Settings.normalize_database_url(f'"{azure_raw}"', is_production=True) == norm
    assert Settings.normalize_database_url("{{DATABASE_URL}}", is_production=True) == ""

    # Production requires non-empty DATABASE_URL
    assert Settings.normalize_database_url("", is_production=True) == ""
    assert Settings.normalize_database_url("", is_production=False).startswith("sqlite:///")


def test_health_and_db_status(client):
    h = client.get("/health")
    assert h.status_code == 200
    body = h.json()
    assert body["db"] == "ok"
    assert body["db_backend"] in ("postgresql", "sqlite")

    st = client.get("/api/v1/security/db-status")
    assert st.status_code == 200
    sbody = st.json()
    assert sbody["database"]["connected"] is True


def test_azure_postgres_end_to_end_workflows(client):
    proj = client.post(
        "/api/v1/projects",
        json={"name": "Azure PG Test Repo", "description": "PostgreSQL migration verification"},
    )
    assert proj.status_code == 201
    pid = proj.json()["project_id"]

    try:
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
        assert scan.json()["finding_count"] >= 1

        notif = client.get("/api/v1/notifications/count")
        assert notif.status_code == 200
        assert notif.json()["unread"] >= 1

        dash = client.get("/api/v1/dashboard/stats")
        assert dash.status_code == 200
        assert dash.json()["total_scans"] >= 1
        assert dash.json()["active_projects"] >= 1

        trust = client.get("/api/v1/trust/score")
        assert trust.status_code == 200
        assert "trust_score" in trust.json()
    finally:
        # Clean up test project so subsequent tests do not hit free-tier project limit
        client.delete(f"/api/v1/projects/{pid}")
