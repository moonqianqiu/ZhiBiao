"""台账事实人工修改/补充接口测试。"""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from app.core.db import SessionLocal
from app.core.models import AuditLog, Tender, TenderFact, User, UserSession
from app.main import create_app
from app.services import auth as auth_service


def _login(app, username: str) -> TestClient:
    client = TestClient(app)
    resp = client.post("/api/auth/login", json={"username": username, "password": "Password123"})
    assert resp.status_code == 200, resp.text
    return client


def test_manual_fact_edit_and_supplement_permissions() -> None:
    suffix = uuid4().hex[:8]
    user_ids: list = []
    tender_id = None
    try:
        with SessionLocal() as session, session.begin():
            owner = auth_service.create_user(
                session,
                username=f"fact_owner_{suffix}",
                password="Password123",
                role="editor",
                display_name="台账编辑",
            )
            other = auth_service.create_user(
                session,
                username=f"fact_other_{suffix}",
                password="Password123",
                role="editor",
                display_name="其他编辑",
            )
            viewer = auth_service.create_user(
                session,
                username=f"fact_viewer_{suffix}",
                password="Password123",
                role="viewer",
                display_name="台账访客",
            )
            user_ids = [owner.id, other.id, viewer.id]
            tender = Tender(
                filename=f"fact_edit_{suffix}.pdf",
                status="ready",
                meta={},
                owner_id=owner.id,
                page_count=210,
            )
            session.add(tender)
            session.flush()
            tender_id = tender.id
            session.add(
                TenderFact(
                    tender_id=tender_id,
                    fact_key="deadline",
                    value="投标截止时间止，投标人少于3个的，招标人将重新招标",
                    page=43,
                    source_quote="投标截止时间止，投标人少于3个的",
                    state="ok",
                )
            )

        app = create_app()
        c_owner = _login(app, f"fact_owner_{suffix}")
        c_other = _login(app, f"fact_other_{suffix}")
        c_viewer = _login(app, f"fact_viewer_{suffix}")

        resp = c_owner.put(
            f"/api/tenders/{tender_id}/facts/deadline",
            json={"value": "2023-11-14 13:30:00", "page": 20, "source_quote": ""},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["value"] == "2023-11-14 13:30:00"
        assert data["page"] == 20
        assert data["state"] == "ok"
        assert not data["source_quote"]

        facts = c_owner.get(f"/api/tenders/{tender_id}/facts").json()
        deadline = next(f for f in facts if f["fact_key"] == "deadline")
        assert deadline["value"] == "2023-11-14 13:30:00"
        assert deadline["page"] == 20

        # 缺失字段可以补充新增
        resp = c_owner.put(
            f"/api/tenders/{tender_id}/facts/bid_validity",
            json={"value": "90 日历天", "page": 21},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["fact_key"] == "bid_validity"

        # 越界页码与未知字段拒绝
        assert c_owner.put(
            f"/api/tenders/{tender_id}/facts/deadline",
            json={"value": "2023-11-14 13:30:00", "page": 999},
        ).status_code == 400
        assert c_owner.put(
            f"/api/tenders/{tender_id}/facts/not_a_fact",
            json={"value": "x"},
        ).status_code == 400

        # 其他编辑者不能改；只读访客不能改
        assert c_other.put(
            f"/api/tenders/{tender_id}/facts/deadline",
            json={"value": "2023-11-15 09:00:00"},
        ).status_code == 403
        assert c_viewer.put(
            f"/api/tenders/{tender_id}/facts/deadline",
            json={"value": "2023-11-15 09:00:00"},
        ).status_code == 403
    finally:
        with SessionLocal() as session, session.begin():
            if tender_id is not None:
                session.query(TenderFact).filter(TenderFact.tender_id == tender_id).delete()
                session.query(Tender).filter(Tender.id == tender_id).delete()
            if user_ids:
                session.query(AuditLog).filter(AuditLog.actor_id.in_(user_ids)).delete()
                session.query(UserSession).filter(UserSession.user_id.in_(user_ids)).delete()
                session.query(User).filter(User.id.in_(user_ids)).delete()