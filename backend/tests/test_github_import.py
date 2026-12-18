from __future__ import annotations

import io
import json
import os
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.api.v1.endpoints import projects as projects_ep
from app.db.database import SessionLocal
from app.models.project import Project
from app.models.scan import Scan


class _FakeHTTPResponse:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_list_github_repos_success(client, monkeypatch):
    monkeypatch.setattr(projects_ep.settings, "CLERK_SECRET_KEY", "sk_test_clerk_placeholder")

    def fake_urlopen(req, timeout=10):
        url = req.full_url
        if "api.clerk.com" in url:
            return _FakeHTTPResponse([{"token": "gho_fake_token_123"}])
        if "api.github.com/user/repos" in url:
            return _FakeHTTPResponse(
                [
                    {
                        "id": 101,
                        "name": "private-api",
                        "full_name": "acme/private-api",
                        "description": "Internal service",
                        "html_url": "https://github.com/acme/private-api",
                        "private": True,
                        "language": "Python",
                    }
                ]
            )
        raise AssertionError(f"Unexpected URL: {url}")

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        res = client.get("/api/v1/projects/github/repos")

    assert res.status_code == 200
    body = res.json()
    assert len(body["items"]) == 1
    assert body["items"][0]["full_name"] == "acme/private-api"
    assert body["items"][0]["private"] is True


def test_list_github_repos_not_connected_returns_400(client, monkeypatch):
    monkeypatch.setattr(projects_ep.settings, "CLERK_SECRET_KEY", "sk_test_clerk_placeholder")

    def fake_urlopen(req, timeout=10):
        raise urllib.error.HTTPError(
            req.full_url,
            404,
            "Not Found",
            hdrs=None,
            fp=io.BytesIO(b'{"errors":[]}'),
        )

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        res = client.get("/api/v1/projects/github/repos")

    assert res.status_code == 400
    assert "GitHub account not connected" in res.json()["detail"]


@pytest.fixture(autouse=True)
def _clean_test_projects():
    yield
    db = SessionLocal()
    try:
        projs = (
            db.query(Project)
            .filter(Project.name.in_(["Blank Project", "Acme Private Repo", "Private Scan Target"]))
            .all()
        )
        pids = [p.id for p in projs]
        if pids:
            db.query(Scan).filter(Scan.project_id.in_(pids)).delete(synchronize_session=False)
            db.query(Project).filter(Project.id.in_(pids)).delete(synchronize_session=False)
            db.commit()
    finally:
        db.close()


def test_trigger_project_webhook_requires_github_url(client):
    proj = client.post("/api/v1/projects", json={"name": "Blank Project", "source_type": "blank"})
    assert proj.status_code == 201
    pid = proj.json()["project_id"]

    res = client.post(f"/api/v1/projects/{pid}/webhook")
    assert res.status_code == 400
    assert "no linked GitHub URL" in res.json()["detail"]


def test_trigger_project_webhook_queues_scan_with_token(client, monkeypatch):
    monkeypatch.setattr(projects_ep.settings, "CLERK_SECRET_KEY", "sk_test_clerk_placeholder")

    proj = client.post(
        "/api/v1/projects",
        json={
            "name": "Acme Private Repo",
            "source_type": "github",
            "github_url": "https://github.com/acme/private-api",
        },
    )
    assert proj.status_code == 201
    pid = proj.json()["project_id"]

    with patch.object(projects_ep, "_get_clerk_github_token", return_value="gho_secret_token_abc"), patch.object(
        projects_ep, "process_github_webhook"
    ) as mock_bg:
        res = client.post(f"/api/v1/projects/{pid}/webhook")

    assert res.status_code == 200
    assert res.json()["status"] == "accepted"
    mock_bg.assert_called_once()
    call_args = mock_bg.call_args[0]
    assert call_args[1] == pid
    assert call_args[2] == "https://github.com/acme/private-api"
    assert call_args[3] == "gho_secret_token_abc"


def test_process_github_webhook_uses_askpass_and_persists_scan(client):
    proj = client.post(
        "/api/v1/projects",
        json={
            "name": "Private Scan Target",
            "source_type": "github",
            "github_url": "https://github.com/acme/secret-repo",
        },
    )
    assert proj.status_code == 201
    pid = proj.json()["project_id"]

    captured = {}

    def fake_run(cmd, check=True, capture_output=True, timeout=45, env=None):
        captured["cmd"] = cmd
        captured["env"] = dict(env or {})
        tmpdir = cmd[-1]
        sample_file = os.path.join(tmpdir, "app.py")
        with open(sample_file, "w", encoding="utf-8") as f:
            f.write("result = eval(user_input)\n")
        assert os.path.exists(captured["env"]["GIT_ASKPASS"])
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    with patch("subprocess.run", side_effect=fake_run):
        projects_ep.process_github_webhook(
            SessionLocal,
            pid,
            "https://github.com/acme/secret-repo",
            github_token="gho_private_test_token",
        )

    assert captured["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert captured["env"]["SENTINEL_GIT_TOKEN"] == "gho_private_test_token"
    assert "gho_private_test_token" not in " ".join(captured["cmd"])
    assert not os.path.exists(captured["env"]["GIT_ASKPASS"])

    db = SessionLocal()
    try:
        scans = db.query(Scan).filter(Scan.project_id == pid).all()
        assert len(scans) == 1
        assert scans[0].target == "https://github.com/acme/secret-repo"
        assert scans[0].finding_count >= 1

        updated_proj = db.query(Project).filter(Project.id == pid).first()
        assert updated_proj is not None
        assert updated_proj.scan_count == 1
    finally:
        db.close()
