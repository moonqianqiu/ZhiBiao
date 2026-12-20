"""运行监控：审计日志与全局用量看板。"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.schemas import AuditOut
from app.core.db import get_session
from app.services import audit, usage

router = APIRouter(tags=["monitor"])


@router.get("/audit", response_model=AuditOut)
def list_audit_logs(
    action: str | None = Query(None, description="动作筛选，如 tender.upload"),
    tender_id: UUID | None = Query(None),
    result: str | None = Query(None, description="ok | error"),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
) -> AuditOut:
    data = audit.list_logs(
        session,
        action=action,
        tender_id=tender_id,
        result=result,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return AuditOut(**data)


@router.delete("/audit")
def clear_audit_logs(
    action: str | None = Query(None, description="动作筛选，如 tender.upload"),
    tender_id: UUID | None = Query(None),
    result: str | None = Query(None, description="ok | error"),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    session: Session = Depends(get_session),
) -> dict:
    deleted = audit.clear_logs(
        session,
        action=action,
        tender_id=tender_id,
        result=result,
        date_from=date_from,
        date_to=date_to,
    )
    filters = {
        k: (str(v) if v is not None else "")
        for k, v in {
            "action": action,
            "tender_id": tender_id,
            "result": result,
            "date_from": date_from,
            "date_to": date_to,
        }.items()
        if v is not None
    }
    audit.record(
        session,
        "audit.clear",
        object_type="audit",
        detail={"deleted": deleted, **({"filters": filters} if filters else {})},
    )
    session.commit()
    return {"deleted": deleted}


@router.delete("/usage")
def clear_usage_runs(
    tender_id: UUID | None = Query(None, description="只清理指定项目的调用记录"),
    session: Session = Depends(get_session),
) -> dict:
    deleted = usage.clear_runs(session, tender_id=tender_id)
    audit.record(
        session,
        "usage.clear",
        object_type="usage",
        object_id=str(tender_id) if tender_id is not None else None,
        tender_id=tender_id,
        detail={"deleted": deleted},
    )
    session.commit()
    return {"deleted": deleted}


@router.get("/usage/summary")
def usage_summary(
    days: int = Query(30, ge=1, le=180),
    session: Session = Depends(get_session),
) -> dict:
    return usage.dashboard(session, days)


@router.get("/usage/daily")
def usage_daily(
    days: int = Query(30, ge=1, le=180),
    session: Session = Depends(get_session),
) -> dict:
    data = usage.dashboard(session, days)
    return {"days": data["days"], "items": data["daily"]}


@router.get("/usage/by-model")
def usage_by_model(
    days: int = Query(30, ge=1, le=180),
    session: Session = Depends(get_session),
) -> dict:
    data = usage.dashboard(session, days)
    return {
        "days": data["days"],
        "by_model": data["by_model"],
        "by_stage": data["by_stage"],
        "by_tender": data["by_tender"],
        "by_user": data["by_user"],
    }


@router.get("/usage/by-user")
def usage_by_user(
    days: int = Query(30, ge=1, le=180),
    session: Session = Depends(get_session),
) -> dict:
    data = usage.dashboard(session, days)
    return {"days": data["days"], "items": data["by_user"]}