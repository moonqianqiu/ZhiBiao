"""路由层共享的取数与鉴权助手。"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.models import Tender
from app.services import auth as auth_service


def _ensure_access(tender: Tender) -> Tender:
    if not auth_service.can_access_tender(auth_service.current_actor(), tender):
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "无权访问其他人的项目"},
        )
    return tender


def get_tender_or_404(session: Session, tender_id: UUID) -> Tender:
    """取未删除的项目并校验访问权限。"""
    tender = session.get(Tender, tender_id)
    if tender is None or tender.deleted_at is not None:
        raise HTTPException(status_code=404, detail="招标文件不存在")
    return _ensure_access(tender)


def get_any_tender_or_404(session: Session, tender_id: UUID) -> Tender:
    """含回收站里的项目：恢复、彻底删除、清理这三个动作要用。"""
    tender = session.get(Tender, tender_id)
    if tender is None:
        raise HTTPException(status_code=404, detail="招标文件不存在")
    return _ensure_access(tender)