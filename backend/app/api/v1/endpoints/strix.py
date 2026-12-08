"""Strix Autonomous Multi-Agent Pentesting API Endpoints & Real-Time SSE Stream."""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.rate_limit import safe_rate_limiter
from app.services.strix_engine.orchestrator import StrixOrchestrator
from app.services.strix_engine.recon_tools import decode_jwt_unverified
from app.services.strix_engine.run_store import get_run_store
from app.services.strix_engine.skills_registry import SCAN_MODE_CONFIGS, get_skill_registry

router = APIRouter(prefix="/strix", tags=["Strix Autonomous Pentest"])
_orchestrator = StrixOrchestrator()


def _safe_optional_user_id(request: Request) -> Optional[str]:
    """Resolve user id if a valid token is present without failing if DB/auth is unavailable."""
    try:
        from app.api.v1.deps import get_token
        from app.core.clerk import verify_clerk_token
        from app.core.security import decode_token

        token, maybe_clerk = get_token(request)
        if not token:
            return None
        if maybe_clerk:
            payload = verify_clerk_token(token)
            if payload and payload.get("sub"):
                return str(payload["sub"])
        payload = decode_token(token)
        if payload and payload.get("sub"):
            return str(payload["sub"])
    except Exception:
        return None
    return None


class StrixRunCreateRequest(BaseModel):
    target: str = Field(..., min_length=1, max_length=2048, description="Target URL, repo://, or snippet:// label")
    scan_mode: str = Field(default="standard", pattern="^(quick|standard|deep|diff)$")
    source_code: Optional[str] = Field(default=None, description="Optional source code / diff for whitebox or hybrid mode")
    requested_skills: Optional[List[str]] = Field(default=None, description="Specific Strix vulnerability/framework playbooks")
    jwt_token: Optional[str] = Field(default=None, description="Optional sample JWT to audit for auth weaknesses")
    allow_private_targets: bool = Field(default=False, description="Allow localhost/RFC1918 targets in non-production")


class StrixControlRequest(BaseModel):
    action: str = Field(..., pattern="^(pause|resume|stop)$")


class JwtAnalyzeRequest(BaseModel):
    token: str = Field(..., min_length=5)


@router.get("/skills")
def list_strix_skills():
    """List all bundled Strix vulnerability, framework, cloud, protocol, and analysis playbooks."""
    reg = get_skill_registry()
    return {
        "total": len(reg.list_skills()),
        "scan_modes": SCAN_MODE_CONFIGS,
        "categories": reg.grouped_skills(include_internal=True),
    }


@router.post("/runs", dependencies=[Depends(safe_rate_limiter(times=10, seconds=60))])
async def launch_strix_run(
    body: StrixRunCreateRequest,
    user_id: Optional[str] = Depends(_safe_optional_user_id),
):
    """Launch an autonomous multi-agent Strix pentest run with real-time SSE telemetry."""
    settings = get_settings()
    allow_private = bool(body.allow_private_targets and not settings.is_production)
    run = _orchestrator.launch_run(
        target=body.target,
        scan_mode=body.scan_mode,
        source_code=body.source_code,
        requested_skills=body.requested_skills,
        jwt_token=body.jwt_token,
        allow_private_targets=allow_private,
        user_id=user_id,
    )
    return {
        "run_id": run["run_id"],
        "status": run["status"],
        "phase": run["phase"],
        "target": run["target"],
        "scan_mode": run["scan_mode"],
        "stream_url": f"/api/v1/strix/runs/{run['run_id']}/stream",
        "run": run,
    }


@router.get("/runs", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def list_strix_runs(
    limit: int = 25,
    user_id: Optional[str] = Depends(_safe_optional_user_id),
):
    store = get_run_store()
    return {"items": store.list_runs(user_id=user_id, limit=min(limit, 100))}


@router.get("/runs/{run_id}", dependencies=[Depends(safe_rate_limiter(times=60, seconds=60))])
def get_strix_run(run_id: str):
    store = get_run_store()
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Strix run not found")
    return run


@router.get("/runs/{run_id}/stream")
async def stream_strix_run(run_id: str):
    """Real-time Server-Sent Events (SSE) stream of agent graph, probes, logs, and findings."""
    store = get_run_store()
    if store.get_run(run_id) is None:
        raise HTTPException(status_code=404, detail="Strix run not found")

    async def _sse_gen():
        async for ev in store.subscribe(run_id):
            payload = json.dumps(ev, default=str)
            yield f"event: {ev['event']}\ndata: {payload}\n\n"

    return StreamingResponse(
        _sse_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/runs/{run_id}/control", dependencies=[Depends(safe_rate_limiter(times=20, seconds=60))])
def control_strix_run(run_id: str, body: StrixControlRequest):
    store = get_run_store()
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Strix run not found")
    coord = store.get_coordinator(run_id)
    if coord is None:
        raise HTTPException(status_code=409, detail="Run is no longer active")

    if body.action == "pause":
        coord.pause()
        store.update_run(run_id, {"status": "paused"})
    elif body.action == "resume":
        coord.resume()
        store.update_run(run_id, {"status": "running"})
    elif body.action == "stop":
        coord.stop()
        store.update_run(run_id, {"status": "stopped"}, persist=True)
        store.close_stream(run_id)

    return {"run_id": run_id, "action": body.action, "status": store.get_run(run_id)["status"]}


@router.get("/runs/{run_id}/sarif", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def export_strix_sarif(run_id: str):
    store = get_run_store()
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Strix run not found")
    sarif = run.get("sarif")
    if not sarif:
        raise HTTPException(status_code=409, detail="SARIF output not yet generated for this run")
    return JSONResponse(
        content=sarif,
        media_type="application/sarif+json",
        headers={"Content-Disposition": f'attachment; filename="{run_id}.sarif.json"'},
    )


@router.get("/runs/{run_id}/report", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def export_strix_report(run_id: str, format: str = "markdown"):
    store = get_run_store()
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Strix run not found")
    if format == "json":
        return run
    md = run.get("markdown_report") or "# Report pending"
    return Response(
        content=md,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{run_id}.md"'},
    )


@router.post("/jwt/analyze", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def analyze_jwt(body: JwtAnalyzeRequest):
    return decode_jwt_unverified(body.token)
