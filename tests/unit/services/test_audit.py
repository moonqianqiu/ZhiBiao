"""审计日志：写入、筛选、项目关联与删除后保留。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.db import SessionLocal
from app.core.models import AuditLog, Tender
from app.services import audit


@pytest.fixture()
def tender_id():
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_audit_{uuid4().hex}.pdf", status="uploaded", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    with SessionLocal() as session, session.begin():
        session.query(AuditLog).filter(AuditLog.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()


def test_record_and_list_filters(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        audit.record(
            session,
            "tender.upload",
            object_type="tender",
            object_id=tender_id,
            tender_id=tender_id,
            detail={"filename": "测试.pdf", "nested": {"id": uuid4()}},
        )
        audit.record(
            session,
            "section.update",
            object_type="section",
            object_id="1",
            tender_id=tender_id,
            detail={"seq": 1},
        )

    with SessionLocal() as session:
        got = audit.list_logs(session, tender_id=tender_id)
        assert got["total"] == 2
        assert got["items"][0]["action"] == "section.update"
        assert got["items"][1]["tender_filename"].startswith("test_audit_")
        assert "tender.upload" in got["actions"]

        filtered = audit.list_logs(session, action="tender.upload", tender_id=tender_id)
        assert filtered["total"] == 1
        assert filtered["items"][0]["detail"]["filename"] == "测试.pdf"
        # UUID 等不可 JSON 序列化的值在写入前会被转成字符串
        assert isinstance(filtered["items"][0]["detail"]["nested"]["id"], str)


def test_log_is_kept_after_tender_removed(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        audit.record(
            session,
            "tender.purge",
            object_type="tender",
            object_id=tender_id,
            tender_id=tender_id,
            detail={"filename": "已删除.pdf"},
        )
    with SessionLocal() as session, session.begin():
        session.query(Tender).filter(Tender.id == tender_id).delete()

    with SessionLocal() as session:
        got = audit.list_logs(session, action="tender.purge", tender_id=tender_id)
    assert got["total"] == 1
    assert got["items"][0]["tender_filename"] == "已删除.pdf"