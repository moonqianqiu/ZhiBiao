"""操作审计：集中记录关键写操作，支持列表筛选。

审计写入失败只记日志，不反咬业务请求；单机阶段 actor 记为 local/空，
表结构预留 actor_id，多用户上线后直接填 users.id。
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.models import AuditLog, Tender

log = logging.getLogger("zhibiao.audit")


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (UUID, Path, datetime, date)):
        return str(value)
    return value


def _resolve_actor(
    actor_id: UUID | None, actor_name: str | None
) -> tuple[UUID | None, str]:
    """显式传入优先；否则取当前登录用户；CLI/worker 无上下文时落回 local。"""
    if actor_id is not None or actor_name is not None:
        return actor_id, actor_name or "local"
    from app.services.auth import current_actor

    actor = current_actor()
    if actor is not None:
        return actor.id, actor.display_name or actor.username
    return None, "local"


def record(
    session: Session,
    action: str,
    *,
    object_type: str = "",
    object_id: str | UUID | None = None,
    tender_id: UUID | None = None,
    result: str = "ok",
    detail: dict[str, Any] | None = None,
    actor_name: str | None = None,
    actor_id: UUID | None = None,
) -> AuditLog:
    """在调用方事务里写一条审计；调用方负责 commit。"""
    resolved_id, resolved_name = _resolve_actor(actor_id, actor_name)
    row = AuditLog(
        actor_id=resolved_id,
        actor_name=resolved_name,
        action=action,
        object_type=object_type,
        object_id=str(object_id) if object_id is not None else None,
        tender_id=tender_id,
        result=result,
        detail=_jsonable(detail or {}),
    )
    session.add(row)
    return row


def log_action(
    action: str,
    *,
    object_type: str = "",
    object_id: str | UUID | None = None,
    tender_id: UUID | None = None,
    result: str = "ok",
    detail: dict[str, Any] | None = None,
    actor_name: str | None = None,
    actor_id: UUID | None = None,
) -> None:
    """独立事务写审计（路由动作完成后调用），失败不影响主流程。"""
    resolved_id, resolved_name = _resolve_actor(actor_id, actor_name)
    try:
        with SessionLocal() as session, session.begin():
            record(
                session,
                action,
                object_type=object_type,
                object_id=object_id,
                tender_id=tender_id,
                result=result,
                detail=detail,
                actor_name=resolved_name,
                actor_id=resolved_id,
            )
    except Exception:  # noqa: BLE001 - 审计失败不能拖垮业务
        log.exception("写审计日志失败：%s", action)


def _filters(
    *,
    action: str | None = None,
    tender_id: UUID | None = None,
    result: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> list:
    where = []
    if action:
        where.append(AuditLog.action == action)
    if tender_id is not None:
        where.append(AuditLog.tender_id == tender_id)
    if result:
        where.append(AuditLog.result == result)
    if date_from is not None:
        where.append(func.date(AuditLog.created_at) >= date_from)
    if date_to is not None:
        where.append(func.date(AuditLog.created_at) <= date_to)
    return where


def clear_logs(
    session: Session,
    *,
    action: str | None = None,
    tender_id: UUID | None = None,
    result: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> int:
    """按与列表相同的筛选条件删除审计日志，返回删除条数；调用方负责提交。"""
    where = _filters(
        action=action,
        tender_id=tender_id,
        result=result,
        date_from=date_from,
        date_to=date_to,
    )
    result_obj = session.execute(delete(AuditLog).where(*where))
    return int(result_obj.rowcount or 0)


def list_logs(
    session: Session,
    *,
    action: str | None = None,
    tender_id: UUID | None = None,
    result: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    where = _filters(
        action=action,
        tender_id=tender_id,
        result=result,
        date_from=date_from,
        date_to=date_to,
    )

    total = int(session.scalar(select(func.count(AuditLog.id)).where(*where)) or 0)
    rows = session.execute(
        select(AuditLog, Tender.filename)
        .outerjoin(Tender, Tender.id == AuditLog.tender_id)
        .where(*where)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    items = []
    for row, filename in rows:
        detail = row.detail or {}
        items.append(
            {
                "id": row.id,
                "created_at": row.created_at,
                "actor_id": row.actor_id,
                "actor_name": row.actor_name or "local",
                "action": row.action,
                "object_type": row.object_type,
                "object_id": row.object_id,
                "tender_id": row.tender_id,
                "tender_filename": filename or detail.get("filename") or "",
                "result": row.result,
                "detail": detail,
            }
        )
    actions = [
        str(x)
        for x in session.scalars(
            select(AuditLog.action).distinct().order_by(AuditLog.action)
        ).all()
    ]
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "actions": actions,
    }