"""上传同名文件：回收站里的旧项目不复用，历史未归属项目被编辑重传后归到当前账号。"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import AuditLog, BidderProfile, Job, Tender, User, UserSession
from app.main import create_app
from app.services import auth as auth_service
from app.services import pipeline


def test_upload_reuses_only_active_project_and_claims_unowned() -> None:
    suffix = uuid4().hex[:8]
    username = f"upload_editor_{suffix}"
    user_id = None
    profile_id = None
    tender_ids: list = []
    filenames = [f"deleted_{suffix}.pdf", f"legacy_{suffix}.pdf"]
    cfg = get_settings()
    try:
        with SessionLocal() as session, session.begin():
            user = auth_service.create_user(
                session,
                username=username,
                password="Password123",
                role="editor",
                display_name="上传编辑",
            )
            user_id = user.id
            profile = BidderProfile(name="上传测试资料", owner_id=user.id)
            session.add(profile)
            session.flush()
            profile_id = profile.id
            deleted = Tender(
                filename=filenames[0],
                status="ready",
                meta={},
                owner_id=user.id,
                bidder_profile_id=profile.id,
                deleted_at=datetime.now(timezone.utc),
            )
            legacy = Tender(
                filename=filenames[1],
                status="ready",
                meta={},
                owner_id=None,
                bidder_profile_id=profile.id,
            )
            session.add_all([deleted, legacy])
            session.flush()
            deleted_id, legacy_id = deleted.id, legacy.id
            tender_ids.extend([deleted_id, legacy_id])

        app = create_app()
        client = TestClient(app)
        resp = client.post("/api/auth/login", json={"username": username, "password": "Password123"})
        assert resp.status_code == 200, resp.text

        body = b"%PDF-1.4\n"
        # 回收站里的同名项目：应新建一个活动项目，而不是复用隐藏的旧记录
        resp = client.post(
            "/api/tenders",
            files={"file": (filenames[0], body, "application/pdf")},
            data={"mode": "assist"},
        )
        assert resp.status_code == 200, resp.text
        created = resp.json()["tender"]
        new_id = UUID(created["id"])
        tender_ids.append(new_id)
        assert new_id != deleted_id
        assert created["owner_id"] == str(user_id)

        # 历史无归属的同名项目：复用并归到当前编辑账号
        resp = client.post(
            "/api/tenders",
            files={"file": (filenames[1], body, "application/pdf")},
            data={"mode": "assist"},
        )
        assert resp.status_code == 200, resp.text
        reused = resp.json()["tender"]
        assert UUID(reused["id"]) == legacy_id
        assert reused["owner_id"] == str(user_id)

        with SessionLocal() as session:
            old = session.get(Tender, deleted_id)
            assert old is not None and old.deleted_at is not None
            new = session.get(Tender, new_id)
            assert new is not None and new.deleted_at is None and new.owner_id == user_id
            legacy = session.get(Tender, legacy_id)
            assert legacy is not None and legacy.owner_id == user_id
    finally:
        with SessionLocal() as session, session.begin():
            if tender_ids:
                session.query(Job).filter(Job.tender_id.in_(tender_ids)).delete()
                session.query(AuditLog).filter(AuditLog.tender_id.in_(tender_ids)).delete()
                session.query(Tender).filter(Tender.id.in_(tender_ids)).delete()
            if profile_id is not None:
                session.query(BidderProfile).filter(BidderProfile.id == profile_id).delete()
            if user_id is not None:
                session.query(AuditLog).filter(AuditLog.actor_id == user_id).delete()
                session.query(UserSession).filter(UserSession.user_id == user_id).delete()
                session.query(User).filter(User.id == user_id).delete()
        for tid in tender_ids:
            (cfg.upload_dir / f"{tid}.pdf").unlink(missing_ok=True)
            shutil.rmtree(pipeline.artifacts_dir(tid), ignore_errors=True)