from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from pymongo import DESCENDING
from pymongo.database import Database

from app.api.v1.deps import get_current_active_user
from app.core.rate_limit import safe_rate_limiter
from app.db.database import get_db, get_db_handle
from app.db.repositories import count_docs, find_many_docs, find_one_doc, insert_doc, update_one_doc
from app.models.project import Project
from app.models.report import Report
from app.models.scan import Scan
from app.services.report_service import REPORTS_DIR, generate_report_for_scan
from app.services.strix_engine.sarif import build_sarif_report

router = APIRouter(prefix="/reports", tags=["reports"])


class ReportOut(BaseModel):
    report_id: str
    scan_id: str
    status: str
    format: str
    finding_count: int
    max_cvss: Optional[float]
    file_size_bytes: Optional[int]
    created_at: str
    download_url: str


def _bg_generate(
    *,
    report_id: str,
    scan_id: str,
    scan_target: str,
    scan_type: str,
    result_json: str,
    risk_score: int,
    risk_level: str,
    user_name: str,
    project_name: Optional[str],
) -> None:
    """Background task: generate PDF and update MongoDB report document."""
    db = get_db_handle()
    try:
        report = find_one_doc(db, "reports", Report, {"id": report_id})
        if not report:
            return

        file_path, size = generate_report_for_scan(
            scan_id=scan_id,
            scan_target=scan_target,
            scan_type=scan_type,
            result_json=result_json,
            risk_score=risk_score,
            risk_level=risk_level,
            user_name=user_name,
            project_name=project_name,
        )
        update_one_doc(
            db,
            "reports",
            {"id": report_id},
            {"status": "ready", "file_path": file_path, "file_size_bytes": size},
        )
    except Exception as exc:
        update_one_doc(
            db,
            "reports",
            {"id": report_id},
            {"status": "error", "error_message": str(exc)[:500]},
        )


@router.post("/generate/{scan_id}", response_model=ReportOut, status_code=202, dependencies=[Depends(safe_rate_limiter(times=10, seconds=60))])
def generate_report(
    scan_id: str,
    background_tasks: BackgroundTasks,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    from app.core.subscription import get_user_limits

    limits = get_user_limits(user.subscription_tier)
    if not limits.get("pdf", False):
        raise HTTPException(status_code=403, detail="PDF generation is not available on your current plan. Please upgrade to Pro or Enterprise.")

    scan = find_one_doc(db, "scans", Scan, {"id": scan_id, "user_id": user.id})
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    if scan.status != "completed":
        raise HTTPException(status_code=400, detail="Scan has not completed yet")

    existing = find_one_doc(
        db,
        "reports",
        Report,
        {"scan_id": scan_id, "user_id": user.id, "status": "ready"},
        sort=[("created_at", DESCENDING)],
    )
    if existing:
        return _report_to_out(existing)

    report = Report(
        scan_id=scan_id,
        user_id=user.id,
        format="pdf",
        status="generating",
        finding_count=scan.finding_count or 0,
        max_cvss=scan.cvss_max_score,
    )
    insert_doc(db, "reports", report)

    project_name: Optional[str] = None
    if scan.project_id:
        proj = find_one_doc(db, "projects", Project, {"id": scan.project_id})
        if proj:
            project_name = proj.name

    user_name = user.full_name or user.username or user.email
    background_tasks.add_task(
        _bg_generate,
        report_id=report.id,
        scan_id=scan_id,
        scan_target=scan.target,
        scan_type=scan.scan_type or "code",
        result_json=scan.result or "{}",
        risk_score=scan.pii_risk_score,
        risk_level=scan.risk_level,
        user_name=user_name,
        project_name=project_name,
    )
    return _report_to_out(report)


@router.get("", tags=["reports"])
def list_reports(
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
    limit: int = 20,
    offset: int = 0,
):
    total = count_docs(db, "reports", {"user_id": user.id})
    reports = find_many_docs(
        db,
        "reports",
        Report,
        {"user_id": user.id},
        sort=[("created_at", DESCENDING)],
        skip=offset,
        limit=limit,
    )
    return {"total": total, "items": [_report_to_out(r) for r in reports]}


@router.get("/{report_id}", response_model=ReportOut)
def get_report(
    report_id: str,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    report = find_one_doc(db, "reports", Report, {"id": report_id, "user_id": user.id})
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return _report_to_out(report)


@router.get("/{report_id}/download")
def download_report(
    report_id: str,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    report = find_one_doc(db, "reports", Report, {"id": report_id, "user_id": user.id})
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.status != "ready":
        raise HTTPException(status_code=400, detail="Report is not ready yet")
    if not report.file_path:
        raise HTTPException(status_code=500, detail="Report file path missing")

    full_path = REPORTS_DIR / report.file_path
    if not full_path.exists():
        raise HTTPException(status_code=404, detail="Report file not found on disk")

    return FileResponse(
        path=str(full_path),
        media_type="application/pdf",
        filename=f"sentinelnexus_report_{report.scan_id[:8]}.pdf",
    )


def _report_to_out(r: Report) -> ReportOut:
    return ReportOut(
        report_id=r.id,
        scan_id=r.scan_id,
        status=r.status,
        format=r.format,
        finding_count=r.finding_count or 0,
        max_cvss=r.max_cvss,
        file_size_bytes=r.file_size_bytes,
        created_at=r.created_at.isoformat() if r.created_at else "",
        download_url=f"/api/v1/reports/{r.id}/download",
    )


@router.get("/sarif/{scan_id}", dependencies=[Depends(safe_rate_limiter(times=30, seconds=60))])
def export_scan_sarif(
    scan_id: str,
    db: Database = Depends(get_db),
    user=Depends(get_current_active_user),
):
    import json

    scan = find_one_doc(db, "scans", Scan, {"id": scan_id, "user_id": user.id})
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    try:
        raw = json.loads(scan.result or "[]")
        findings = raw if isinstance(raw, list) else raw.get("findings", [])
    except Exception:
        findings = []

    for f in findings:
        if isinstance(f, dict) and not f.get("endpoint"):
            f["endpoint"] = scan.target

    sarif = build_sarif_report(findings)
    return JSONResponse(
        content=sarif,
        media_type="application/sarif+json",
        headers={"Content-Disposition": f'attachment; filename="scan_{scan_id[:8]}.sarif.json"'},
    )
