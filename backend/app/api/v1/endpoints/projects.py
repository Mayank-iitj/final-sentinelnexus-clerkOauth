from __future__ import annotations

import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from loguru import logger
from pydantic import BaseModel, Field
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.v1.deps import get_current_active_user
from app.core.config import get_settings
from app.core.rate_limit import safe_rate_limiter
from app.db.database import get_db, get_db_handle
from app.db.repositories import count_docs, find_many_docs, find_one_doc, insert_doc, update_one_doc
from app.models.project import Project
from app.models.scan import Scan
from app.services.notification_service import create_alerts_from_scan
from app.services.scanners.code_scanner import CodeSecurityScanner
from app.services.strix_engine.url_safety import validate_scan_target

settings = get_settings()

router = APIRouter(prefix="/projects", tags=["projects"])


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=2000)
    source_type: Optional[str] = Field(default="blank")
    github_url: Optional[str] = Field(default=None)
    local_path: Optional[str] = Field(default=None)


class UpdateProjectRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=2000)


class ProjectOut(BaseModel):
    project_id: str
    name: str
    description: Optional[str]
    risk_level: str
    scan_count: int
    open_finding_count: int
    is_archived: bool
    created_at: str


def _to_out(p: Project) -> ProjectOut:
    return ProjectOut(
        project_id=p.id,
        name=p.name,
        description=p.description,
        risk_level=p.risk_level,
        scan_count=p.scan_count or 0,
        open_finding_count=p.open_finding_count or 0,
        is_archived=p.is_archived,
        created_at=p.created_at.isoformat() if p.created_at else "",
    )


def _validate_git_clone_url(raw_url: str) -> str:
    """Validate Git URL against argument injection, ext::, file://, and SSRF."""
    url = (raw_url or "").strip()
    if not url or url.startswith("-") or "ext::" in url.lower():
        raise HTTPException(status_code=400, detail="Invalid repository URL")
    ok, norm, reason = validate_scan_target(url, allow_private_targets=False)
    if not ok or not norm.startswith("https://"):
        raise HTTPException(status_code=400, detail=f"Repository URL rejected by security policy: {reason}")
    return norm


@router.post("", response_model=ProjectOut, status_code=201, dependencies=[Depends(safe_rate_limiter(times=15, seconds=60))])
def create_project(
    body: CreateProjectRequest,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    from app.core.subscription import get_user_limits

    limits = get_user_limits(user.subscription_tier)
    current_projects = count_docs(db, "projects", {"owner_id": user.id, "is_archived": False})
    if current_projects >= limits["projects"]:
        raise HTTPException(status_code=403, detail="Project limit reached. Please upgrade your plan to create more projects.")

    github_url = _validate_git_clone_url(body.github_url) if body.github_url else None

    proj = Project(
        name=body.name,
        description=body.description,
        owner_id=user.id,
        risk_level="low",
        scan_count=0,
        open_finding_count=0,
        meta={
            "source_type": body.source_type,
            "github_url": github_url,
            "local_path": None,
        },
    )
    insert_doc(db, "projects", proj)
    return _to_out(proj)


def _get_clerk_github_token(user, *, required: bool = True) -> Optional[str]:
    """Fetch the user's GitHub OAuth access token from Clerk Backend API."""
    if getattr(user, "oauth_provider", None) != "clerk" or not getattr(user, "oauth_provider_id", None):
        if required:
            raise HTTPException(status_code=400, detail="User is not authenticated via Clerk")
        return None
    if not settings.CLERK_SECRET_KEY:
        if required:
            raise HTTPException(status_code=500, detail="CLERK_SECRET_KEY not configured")
        return None

    clerk_id = user.oauth_provider_id
    url = f"https://api.clerk.com/v1/users/{clerk_id}/oauth_access_tokens/oauth_github"
    req = urllib.request.Request(url)
    req.add_header("Authorization", f"Bearer {settings.CLERK_SECRET_KEY}")
    req.add_header("Accept", "application/json")

    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            clerk_data = json.loads(response.read().decode())
    except urllib.error.HTTPError as e:
        if e.code in (400, 404, 422):
            if required:
                raise HTTPException(status_code=400, detail="GitHub account not connected")
            return None
        if required:
            raise HTTPException(status_code=502, detail=f"Clerk API error ({e.code})")
        logger.warning(f"Clerk GitHub token lookup failed with HTTP {e.code}")
        return None
    except Exception as e:
        if required:
            raise HTTPException(status_code=502, detail=f"Clerk API error: {e}")
        logger.warning(f"Clerk GitHub token lookup failed: {e}")
        return None

    if not clerk_data:
        if required:
            raise HTTPException(status_code=400, detail="GitHub account not connected")
        return None

    github_token = clerk_data[0].get("token")
    if not github_token:
        if required:
            raise HTTPException(status_code=400, detail="No GitHub access token found")
        return None

    return github_token


@router.get("/github/repos", dependencies=[Depends(safe_rate_limiter(times=20, seconds=60))])
def list_github_repos(user=Depends(get_current_active_user)):
    github_token = _get_clerk_github_token(user, required=True)

    gh_url = "https://api.github.com/user/repos?sort=updated&per_page=100"
    gh_req = urllib.request.Request(gh_url)
    gh_req.add_header("Authorization", f"Bearer {github_token}")
    gh_req.add_header("Accept", "application/vnd.github.v3+json")
    gh_req.add_header("User-Agent", "SentinelNexus")

    try:
        with urllib.request.urlopen(gh_req, timeout=10) as response:
            gh_data = json.loads(response.read().decode())
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise HTTPException(status_code=400, detail="GitHub token expired or revoked. Please reconnect GitHub.")
        raise HTTPException(status_code=502, detail=f"GitHub API error ({e.code})")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"GitHub API error: {e}")

    repos = [
        {
            "id": r.get("id"),
            "name": r.get("name"),
            "full_name": r.get("full_name"),
            "description": r.get("description"),
            "html_url": r.get("html_url"),
            "private": r.get("private"),
            "language": r.get("language"),
        }
        for r in gh_data
    ]
    return {"items": repos}


def _persist_project_scan_results(
    db: Database,
    *,
    project_id: str,
    target: str,
    all_findings: list,
    max_score: int,
    engine_name: str,
) -> None:
    risk_level = CodeSecurityScanner.get_risk_level(max_score)
    cvss_scores = [f.cvss_score for f in all_findings if hasattr(f, "cvss_score") and f.cvss_score is not None]
    cvss_max = max(cvss_scores) if cvss_scores else None
    findings_dicts = [f.to_dict() for f in all_findings]

    proj = find_one_doc(db, "projects", Project, {"id": project_id})
    if not proj:
        return

    scan = Scan(
        user_id=proj.owner_id,
        project_id=proj.id,
        target=target,
        scan_type="code",
        status="completed",
        pii_risk_score=max_score,
        risk_level=risk_level,
        cvss_max_score=cvss_max,
        finding_count=len(findings_dicts),
        duration_ms=1000,
        result=json.dumps({"findings": findings_dicts, "score": max_score}),
        meta={"engine": engine_name, "finding_count": len(findings_dicts)},
    )
    insert_doc(db, "scans", scan)

    high_crit = sum(1 for f in findings_dicts if f.get("severity") in ("high", "critical"))
    risk_ord = {"critical": 4, "high": 3, "medium": 2, "low": 1}
    new_risk = risk_level if risk_ord.get(risk_level, 0) > risk_ord.get(proj.risk_level, 0) else proj.risk_level
    update_one_doc(
        db,
        "projects",
        {"id": proj.id},
        {
            "scan_count": (proj.scan_count or 0) + 1,
            "open_finding_count": (proj.open_finding_count or 0) + high_crit,
            "risk_level": new_risk,
            "updated_at": datetime.now(timezone.utc),
        },
    )
    if findings_dicts:
        create_alerts_from_scan(db, scan_id=scan.id, user_id=proj.owner_id, target=scan.target, findings=findings_dicts)


def _create_git_askpass_helper() -> str:
    """Create a temporary GIT_ASKPASS script reading SENTINEL_GIT_TOKEN from env."""
    if os.name == "nt":
        fd, path = tempfile.mkstemp(prefix="sn_askpass_", suffix=".bat")
        script = (
            "@echo off\r\n"
            "echo %~1 | findstr /I \"Username\" >nul\r\n"
            "if %errorlevel%==0 (\r\n"
            "  echo x-access-token\r\n"
            ") else (\r\n"
            "  echo %SENTINEL_GIT_TOKEN%\r\n"
            ")\r\n"
        )
    else:
        fd, path = tempfile.mkstemp(prefix="sn_askpass_", suffix=".sh")
        script = (
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            "  *Username*) printf '%s\\n' 'x-access-token' ;;\n"
            "  *) printf '%s\\n' \"$SENTINEL_GIT_TOKEN\" ;;\n"
            "esac\n"
        )
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(script)
    os.chmod(path, 0o700)
    return path


def process_github_webhook(
    db_factory,
    project_id: str,
    github_url: str,
    github_token: Optional[str] = None,
):
    db = db_factory()
    askpass_path: Optional[str] = None
    try:
        safe_url = _validate_git_clone_url(github_url)
        env = os.environ.copy()
        env["GIT_TERMINAL_PROMPT"] = "0"
        if github_token:
            askpass_path = _create_git_askpass_helper()
            env["GIT_ASKPASS"] = askpass_path
            env["SENTINEL_GIT_TOKEN"] = github_token

        with tempfile.TemporaryDirectory() as tmpdir:
            subprocess.run(
                [
                    "git",
                    "-c",
                    "protocol.ext.allow=never",
                    "-c",
                    "protocol.file.allow=never",
                    "clone",
                    "--depth",
                    "1",
                    "--",
                    safe_url,
                    tmpdir,
                ],
                check=True,
                capture_output=True,
                timeout=45,
                env=env,
            )

            all_findings = []
            max_score = 0
            for root, dirs, files in os.walk(tmpdir):
                for skip in (".git", "node_modules", "venv"):
                    if skip in dirs:
                        dirs.remove(skip)
                for file in files:
                    if file.endswith((".png", ".jpg", ".jpeg", ".pdf", ".zip", ".tar", ".gz", ".pyc", ".exe")):
                        continue
                    filepath = os.path.join(root, file)
                    relpath = os.path.relpath(filepath, tmpdir)
                    try:
                        with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read()
                        findings, score = CodeSecurityScanner.scan_code(content, target=relpath)
                        all_findings.extend(findings)
                        max_score = max(max_score, score)
                    except Exception:
                        pass

            _persist_project_scan_results(
                db,
                project_id=project_id,
                target=safe_url,
                all_findings=all_findings,
                max_score=max_score,
                engine_name="github_webhook_sast",
            )
    except subprocess.CalledProcessError as e:
        stderr = (e.stderr or b"").decode("utf-8", errors="ignore") if isinstance(e.stderr, bytes) else str(e.stderr or "")
        if github_token:
            stderr = stderr.replace(github_token, "***")
        logger.error(f"GitHub Webhook Clone Error (exit={e.returncode}): {stderr[:300]}")
    except Exception as e:
        msg = str(e)
        if github_token:
            msg = msg.replace(github_token, "***")
        logger.error(f"GitHub Webhook Error: {msg}")
    finally:
        if askpass_path and os.path.exists(askpass_path):
            try:
                os.remove(askpass_path)
            except OSError:
                pass


@router.post("/{project_id}/webhook", dependencies=[Depends(safe_rate_limiter(times=10, seconds=60))])
def trigger_project_webhook(
    project_id: str,
    background_tasks: BackgroundTasks,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    proj = find_one_doc(db, "projects", Project, {"id": project_id, "owner_id": user.id})
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    github_url = (proj.meta or {}).get("github_url")
    if not github_url:
        raise HTTPException(status_code=400, detail="Project has no linked GitHub URL")
    safe_url = _validate_git_clone_url(github_url)
    github_token = _get_clerk_github_token(user, required=False)

    background_tasks.add_task(process_github_webhook, get_db_handle, project_id, safe_url, github_token)
    return {"status": "accepted", "message": "Repository scan initiated via webhook"}


def process_local_upload(db_factory, project_id: str, tmpdir: str, saved_paths: List[str]):
    import shutil

    db = db_factory()
    try:
        all_findings = []
        max_score = 0
        for filepath in saved_paths:
            relpath = os.path.relpath(filepath, tmpdir)
            try:
                with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
                    content = f.read()
                findings, score = CodeSecurityScanner.scan_code(content, target=relpath)
                all_findings.extend(findings)
                max_score = max(max_score, score)
            except Exception:
                pass

        _persist_project_scan_results(
            db,
            project_id=project_id,
            target=f"Local Upload ({len(saved_paths)} files)",
            all_findings=all_findings,
            max_score=max_score,
            engine_name="local_upload_sast",
        )
    except Exception as e:
        logger.error(f"Local Upload Scan Error: {e}")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


@router.post("/{project_id}/upload", dependencies=[Depends(safe_rate_limiter(times=10, seconds=60))])
async def upload_project_files(
    project_id: str,
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    proj = find_one_doc(db, "projects", Project, {"id": project_id, "owner_id": user.id})
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    tmpdir = tempfile.mkdtemp()
    tmp_root = Path(tmpdir).resolve()
    saved_paths: List[str] = []
    max_total_bytes = 25 * 1024 * 1024
    total_bytes = 0

    for f in files[:200]:
        if not f.filename:
            continue
        if f.filename.endswith((".png", ".jpg", ".jpeg", ".pdf", ".zip", ".tar", ".gz", ".pyc", ".exe")):
            continue
        safe_parts = [p for p in Path(f.filename.replace("\\", "/")).parts if p not in ("", ".", "..")]
        if not safe_parts:
            continue
        filepath = (tmp_root / Path(*safe_parts)).resolve()
        if not filepath.is_relative_to(tmp_root):
            raise HTTPException(status_code=400, detail="Invalid upload file path")
        filepath.parent.mkdir(parents=True, exist_ok=True)
        content = await f.read()
        total_bytes += len(content)
        if total_bytes > max_total_bytes:
            raise HTTPException(status_code=413, detail="Total upload exceeds 25MB limit")
        with open(filepath, "wb") as out:
            out.write(content)
        saved_paths.append(str(filepath))

    background_tasks.add_task(process_local_upload, get_db_handle, project_id, tmpdir, saved_paths)
    return {"status": "accepted", "message": f"{len(saved_paths)} files queued for scanning"}


@router.get("")
def list_projects(
    include_archived: bool = Query(default=False),
    limit: int = Query(default=20, le=100),
    offset: int = Query(default=0, ge=0),
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    query: dict = {"owner_id": user.id}
    if not include_archived:
        query["is_archived"] = False
    total = count_docs(db, "projects", query)
    projects = find_many_docs(
        db,
        "projects",
        Project,
        query,
        sort=[("created_at", DESCENDING)],
        skip=offset,
        limit=limit,
    )
    return {"total": total, "items": [_to_out(p) for p in projects]}


@router.get("/{project_id}")
def get_project(
    project_id: str,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    proj = find_one_doc(db, "projects", Project, {"id": project_id, "owner_id": user.id})
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    recent_scans = find_many_docs(
        db,
        "scans",
        Scan,
        {"project_id": project_id, "is_archived": False},
        sort=[("created_at", DESCENDING)],
        limit=10,
    )
    scans_data = [
        {
            "scan_id": s.id,
            "target": s.target,
            "scan_type": s.scan_type,
            "risk_level": s.risk_level,
            "score": s.pii_risk_score,
            "cvss_max_score": s.cvss_max_score,
            "finding_count": s.finding_count,
            "created_at": s.created_at.isoformat() if s.created_at else "",
        }
        for s in recent_scans
    ]
    return {**_to_out(proj).model_dump(), "recent_scans": scans_data}


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: str,
    body: UpdateProjectRequest,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    proj = find_one_doc(db, "projects", Project, {"id": project_id, "owner_id": user.id, "is_archived": False})
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    updates: dict = {"updated_at": datetime.now(timezone.utc)}
    if body.name is not None:
        updates["name"] = body.name
        proj.name = body.name
    if body.description is not None:
        updates["description"] = body.description
        proj.description = body.description
    update_one_doc(db, "projects", {"id": project_id, "owner_id": user.id}, updates)
    return _to_out(proj)


@router.delete("/{project_id}", status_code=204)
def archive_project(
    project_id: str,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    proj = find_one_doc(db, "projects", Project, {"id": project_id, "owner_id": user.id})
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    update_one_doc(db, "projects", {"id": project_id, "owner_id": user.id}, {"is_archived": True})
    return None


@router.get("/{project_id}/scans")
def list_project_scans(
    project_id: str,
    limit: int = Query(default=20, le=100),
    offset: int = Query(default=0, ge=0),
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    proj = find_one_doc(db, "projects", Project, {"id": project_id, "owner_id": user.id})
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    query = {"project_id": project_id, "is_archived": False}
    total = count_docs(db, "scans", query)
    scans = find_many_docs(
        db,
        "scans",
        Scan,
        query,
        sort=[("created_at", DESCENDING)],
        skip=offset,
        limit=limit,
    )
    return {
        "total": total,
        "items": [
            {
                "scan_id": s.id,
                "target": s.target,
                "scan_type": s.scan_type,
                "risk_level": s.risk_level,
                "score": s.pii_risk_score,
                "cvss_max_score": s.cvss_max_score,
                "finding_count": s.finding_count,
                "duration_ms": s.duration_ms,
                "created_at": s.created_at.isoformat() if s.created_at else "",
            }
            for s in scans
        ],
    }
