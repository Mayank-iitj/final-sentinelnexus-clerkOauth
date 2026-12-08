"""PentAGI Autonomous Flow, Knowledge Graph, Episodic Memory & Exploit Intel Endpoints."""
from __future__ import annotations

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.rate_limit import safe_rate_limiter
from app.services.pentagi_engine.exploit_intel import ExploitIntelSearcher
from app.services.pentagi_engine.flow_orchestrator import FlowOrchestrator
from app.services.pentagi_engine.flow_store import get_flow_store
from app.services.pentagi_engine.memory_store import get_memory_store

router = APIRouter(prefix="/pentagi", tags=["PentAGI Autonomous Flows"])
_flow_orchestrator = FlowOrchestrator()


def _safe_optional_user_id(request: Request) -> Optional[str]:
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


class FlowCreateRequest(BaseModel):
    target: str = Field(..., min_length=1, max_length=2048)
    goal: str = Field(default="Perform full autonomous security assessment and produce remediation plan", min_length=3, max_length=2000)
    source_code: Optional[str] = Field(default=None)
    jwt_token: Optional[str] = Field(default=None)
    allow_private_targets: bool = Field(default=False)


class FlowControlRequest(BaseModel):
    action: str = Field(..., pattern="^(pause|resume|stop)$")


class MemorySearchRequest(BaseModel):
    query: str = Field(default="", max_length=500)
    limit: int = Field(default=10, ge=1, le=50)
    kind: Optional[str] = Field(default=None)


class MemoryStoreRequest(BaseModel):
    kind: str = Field(default="guide", pattern="^(guide|finding|dead_end|episodic)$")
    title: str = Field(..., min_length=2, max_length=200)
    content: str = Field(..., min_length=3, max_length=2000)
    target: str = Field(default="global", max_length=512)


class IntelSearchRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=200)
    package: Optional[str] = Field(default=None, max_length=120)
    ecosystem: str = Field(default="PyPI", pattern=r"^(PyPI|npm|Go|Maven|RubyGems|crates\.io)$")
    version: Optional[str] = Field(default=None, max_length=60)


@router.post("/flows", dependencies=[Depends(safe_rate_limiter(times=10, seconds=60))])
async def launch_pentagi_flow(
    body: FlowCreateRequest,
    user_id: Optional[str] = Depends(_safe_optional_user_id),
):
    settings = get_settings()
    allow_private = bool(body.allow_private_targets and not settings.is_production)
    flow = _flow_orchestrator.launch_flow(
        target=body.target,
        goal=body.goal,
        source_code=body.source_code,
        jwt_token=body.jwt_token,
        allow_private_targets=allow_private,
        user_id=user_id,
    )
    return {
        "flow_id": flow["flow_id"],
        "status": flow["status"],
        "stream_url": f"/api/v1/pentagi/flows/{flow['flow_id']}/stream",
        "flow": flow,
    }


@router.get("/flows", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def list_pentagi_flows(limit: int = 25, user_id: Optional[str] = Depends(_safe_optional_user_id)):
    return {"items": get_flow_store().list_flows(user_id=user_id, limit=min(limit, 100))}


@router.get("/flows/{flow_id}", dependencies=[Depends(safe_rate_limiter(times=60, seconds=60))])
def get_pentagi_flow(flow_id: str):
    flow = get_flow_store().get_flow(flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="PentAGI flow not found")
    return flow


@router.get("/flows/{flow_id}/stream")
async def stream_pentagi_flow(flow_id: str):
    store = get_flow_store()
    if store.get_flow(flow_id) is None:
        raise HTTPException(status_code=404, detail="PentAGI flow not found")

    async def _gen():
        async for ev in store.subscribe(flow_id):
            yield f"event: {ev['event']}\ndata: {json.dumps(ev, default=str)}\n\n"

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post("/flows/{flow_id}/control", dependencies=[Depends(safe_rate_limiter(times=20, seconds=60))])
def control_pentagi_flow(flow_id: str, body: FlowControlRequest):
    store = get_flow_store()
    if store.get_flow(flow_id) is None:
        raise HTTPException(status_code=404, detail="PentAGI flow not found")
    ok = getattr(store, body.action)(flow_id)
    if not ok:
        raise HTTPException(status_code=409, detail="Flow is no longer active")
    return {"flow_id": flow_id, "action": body.action, "status": store.get_flow(flow_id)["status"]}


@router.get("/flows/{flow_id}/graph", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def get_pentagi_flow_graph(flow_id: str):
    flow = get_flow_store().get_flow(flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="PentAGI flow not found")
    return flow.get("knowledge_graph") or {"nodes": [], "edges": [], "summary": {}}


@router.get("/flows/{flow_id}/sarif", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def export_pentagi_sarif(flow_id: str):
    flow = get_flow_store().get_flow(flow_id)
    if flow is None:
        raise HTTPException(status_code=404, detail="PentAGI flow not found")
    sarif = flow.get("sarif")
    if not sarif:
        raise HTTPException(status_code=409, detail="SARIF output not yet ready")
    return JSONResponse(
        content=sarif,
        media_type="application/sarif+json",
        headers={"Content-Disposition": f'attachment; filename="{flow_id}.sarif.json"'},
    )


@router.get("/memory", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def list_episodic_memory(limit: int = 30):
    return {"items": get_memory_store().list_recent(limit=min(limit, 100))}


@router.post("/memory/search", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def search_episodic_memory(body: MemorySearchRequest):
    return {"items": get_memory_store().search(body.query, limit=body.limit, kind=body.kind)}


@router.post("/memory", dependencies=[Depends(safe_rate_limiter(times=15, seconds=60))])
def add_episodic_memory(body: MemoryStoreRequest):
    entry = get_memory_store().store(
        kind=body.kind,
        title=body.title,
        content=body.content,
        target=body.target,
    )
    return entry


@router.post("/intel/search", dependencies=[Depends(safe_rate_limiter(times=15, seconds=60))])
async def search_exploit_intel(body: IntelSearchRequest):
    sploitus = await ExploitIntelSearcher.search_sploitus(body.query, limit=6)
    osv = None
    if body.package:
        osv = await ExploitIntelSearcher.query_osv(body.package, ecosystem=body.ecosystem, version=body.version)
    return {"sploitus": sploitus, "osv": osv}
