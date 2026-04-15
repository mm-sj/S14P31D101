import csv
import io
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlmodel import Session, select
from datetime import date, datetime
from app.core.database import get_session
from app.core.models import History

router = APIRouter(prefix="/api/history", tags=["history"])


@router.get("")
def get_history(
    target_date: date = Query(default=None, alias="date"),
    session: Session = Depends(get_session)
):
    query = select(History)
    if target_date:
        start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0)
        end = datetime(target_date.year, target_date.month, target_date.day, 23, 59, 59)
        query = query.where(History.timestamp >= start, History.timestamp <= end)
    records = session.exec(query).all()
    return {"code": 0, "message": "ok", "data": records}


@router.get("/summary")
def get_summary(
    target_date: date = Query(default=None, alias="date"),
    session: Session = Depends(get_session)
):
    query = select(History)
    if target_date:
        start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0)
        end = datetime(target_date.year, target_date.month, target_date.day, 23, 59, 59)
        query = query.where(History.timestamp >= start, History.timestamp <= end)
    records = session.exec(query).all()

    total = len(records)
    success = sum(1 for r in records if r.status == "success")
    failed = sum(1 for r in records if r.status == "failed")
    cancelled = sum(1 for r in records if r.status == "cancelled")

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "total": total,
            "success": success,
            "failed": failed,
            "cancelled": cancelled,
            "success_rate": round(success / total * 100, 1) if total > 0 else 0.0
        }
    }


@router.get("/export")
def export_history(
    target_date: date = Query(default=None, alias="date"),
    session: Session = Depends(get_session)
):
    query = select(History)
    if target_date:
        start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0)
        end = datetime(target_date.year, target_date.month, target_date.day, 23, 59, 59)
        query = query.where(History.timestamp >= start, History.timestamp <= end)
    records = session.exec(query).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["id", "timestamp", "action", "target", "arm", "status", "error_code", "error_message", "task_id"])
    for r in records:
        writer.writerow([r.id, r.timestamp, r.action, r.target, r.arm, r.status, r.error_code, r.error_message, r.task_id])

    output.seek(0)
    filename = f"history_{target_date or 'all'}.csv"
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )