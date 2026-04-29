import csv
import io
from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlmodel import Session, select
from datetime import date, datetime
from app.core.database import get_session
from app.core.models import History, PostureHistory
from collections import defaultdict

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

@router.get("/posture")
def get_posture_history(
    date_val: date = Query(..., alias="date"),
    interval_minutes: int = Query(default=5),
    session: Session = Depends(get_session)
):
    start = datetime(date_val.year, date_val.month, date_val.day, 0, 0, 0)
    end = datetime(date_val.year, date_val.month, date_val.day, 23, 59, 59)
    query = select(PostureHistory).where(PostureHistory.timestamp >= start, PostureHistory.timestamp <= end).order_by(PostureHistory.timestamp)
    records = session.exec(query).all()

    grouped = defaultdict(list)
    for r in records:
        minute_bucket = (r.timestamp.minute // interval_minutes) * interval_minutes
        bucket_time = r.timestamp.replace(minute=minute_bucket, second=0, microsecond=0)
        time_str = bucket_time.strftime("%H:%M")
        grouped[time_str].append(r)

    result = []
    status_map = {
        "turtle_neck": "bad",
        "posture_lean": "warning",
        "warning": "warning",
        "normal": "good"
    }

    for t_str, group in sorted(grouped.items()):
        statuses = [status_map.get(r.main_status, "good") for r in group]
        
        if "bad" in statuses:
            rep_status = "bad"
        elif "warning" in statuses:
            rep_status = "warning"
        else:
            rep_status = "good"

        angles = [r.pitch_deg for r in group if r.pitch_deg is not None]
        avg_angle = round(sum(angles)/len(angles), 1) if angles else 0.0

        result.append({
            "time": t_str,
            "status": rep_status,
            "neckAngle": avg_angle
        })

    return {"code": 0, "message": "ok", "data": result}


@router.get("/posture/summary")
def get_posture_summary(
    date_val: date = Query(..., alias="date"),
    session: Session = Depends(get_session)
):
    start = datetime(date_val.year, date_val.month, date_val.day, 0, 0, 0)
    end = datetime(date_val.year, date_val.month, date_val.day, 23, 59, 59)
    query = select(PostureHistory).where(PostureHistory.timestamp >= start, PostureHistory.timestamp <= end).order_by(PostureHistory.timestamp)
    records = session.exec(query).all()

    if not records:
        return {
            "code": 0,
            "message": "ok",
            "data": {
                "good_posture_ratio": 0.0,
                "turtle_neck_count": 0,
                "worst_time_range": "N/A"
            }
        }

    total = len(records)
    good_count = sum(1 for r in records if r.main_status == "normal")
    good_ratio = round(good_count / total * 100, 1)

    turtle_count = sum(1 for r in records if r.main_status == "turtle_neck")

    hour_bad_counts = defaultdict(int)
    for r in records:
        if r.main_status in ["turtle_neck", "warning", "posture_lean"]:
            hour_bad_counts[r.timestamp.hour] += 1
    
    if hour_bad_counts:
        worst_hour = max(hour_bad_counts.items(), key=lambda x: x[1])[0]
        worst_time_range = f"{worst_hour:02d}:00~{worst_hour+1:02d}:00"
    else:
        worst_time_range = "N/A"

    return {
        "code": 0,
        "message": "ok",
        "data": {
            "good_posture_ratio": good_ratio,
            "turtle_neck_count": turtle_count,
            "worst_time_range": worst_time_range
        }
    }