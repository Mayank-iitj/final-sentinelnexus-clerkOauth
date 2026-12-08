from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.v1.deps import get_current_active_user
from app.core.rate_limit import safe_rate_limiter
from app.db.database import get_db
from app.db.repositories import find_many_docs, insert_doc
from app.models.governance import AIAsset, AuditTrail

router = APIRouter(prefix="/governance", tags=["governance"])


class AssetCreate(BaseModel):
    name: str
    asset_type: str
    provider: str


@router.post("/assets", dependencies=[Depends(safe_rate_limiter(times=20, seconds=60))])
def create_asset(
    asset_in: AssetCreate,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    asset = AIAsset(
        user_id=user.id,
        name=asset_in.name,
        asset_type=asset_in.asset_type,
        provider=asset_in.provider,
    )
    insert_doc(db, "ai_assets", asset)

    audit = AuditTrail(
        user_id=user.id,
        action="CREATE",
        resource_type="AIAsset",
        resource_id=asset.id,
        status="success",
        details=f"Created AI asset: {asset.name}",
    )
    insert_doc(db, "audit_trails", audit)
    return asset


@router.get("/assets")
def list_assets(
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    return find_many_docs(db, "ai_assets", AIAsset, {"user_id": user.id})


@router.get("/audit-trail")
def list_audit_trail(
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    return find_many_docs(
        db,
        "audit_trails",
        AuditTrail,
        {"user_id": user.id},
        sort=[("created_at", DESCENDING)],
    )


@router.get("/dashboard")
def get_governance_dashboard(
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    assets = find_many_docs(db, "ai_assets", AIAsset, {"user_id": user.id})
    return {
        "vendors": [
            {"id": "v1", "name": "OpenAI", "service": "GPT-4 API", "trust_score": 950, "status": "Approved"},
            {"id": "v2", "name": "Anthropic", "service": "Claude 3 API", "trust_score": 920, "status": "Approved"},
        ],
        "assets": [
            {
                "id": str(a.id),
                "name": a.name,
                "type": a.asset_type,
                "compliance": "Pass" if a.status == "active" else "Fail",
                "risk": "Low",
            }
            for a in assets
        ],
        "metrics": {
            "total_assets": len(assets),
            "compliant_assets": len([a for a in assets if a.status == "active"]),
            "high_risk_vendors": 0,
        },
    }
