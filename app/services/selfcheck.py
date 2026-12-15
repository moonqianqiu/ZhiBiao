"""读标自检的库侧装配：取页文本 → 交给 scanner。"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.models import Page
from app.selfcheck.scanner import SelfCheckResult, scan_pages


def load_pages(session: Session, tender_id: UUID) -> list[tuple[int, str]]:
    rows = session.execute(
        select(Page.page_no, Page.text).where(Page.tender_id == tender_id).order_by(Page.page_no)
    ).all()
    return [(int(no), str(text or "")) for no, text in rows]


def build(session: Session, tender_id: UUID) -> SelfCheckResult:
    return scan_pages(load_pages(session, tender_id))