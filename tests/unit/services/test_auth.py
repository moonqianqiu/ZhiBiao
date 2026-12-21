"""本地多用户：密码哈希、会话生命周期、角色权限与项目归属。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.models import AuditLog, Run, Tender, User, UserSession
from app.main import create_app
from app.services import audit, auth as auth_service, usage


def _cleanup(user_ids: list, tender_ids: list) -> None:
    with SessionLocal() as session, session.begin():
        if tender_ids:
            session.query(Run).filter(Run.tender_id.in_(tender_ids)).delete()
            session.query(Tender).filter(Tender.id.in_(tender_ids)).delete()
        if user_ids:
            session.query(AuditLog).filter(AuditLog.actor_id.in_(user_ids)).delete()
            session.query(UserSession).filter(UserSession.user_id.in_(user_ids)).delete()
            session.query(User).filter(User.id.in_(user_ids)).delete()


def test_password_hash_roundtrip() -> None:
    encoded = auth_service.hash_password("Zhibiao@2026")
    assert encoded.startswith("pbkdf2_sha256$")
    assert "Zhibiao@2026" not in encoded
    assert auth_service.verify_password("Zhibiao@2026", encoded)
    assert not auth_service.verify_password("wrong-password", encoded)
    assert not auth_service.verify_password("Zhibiao@2026", "broken")


def test_input_validation() -> None:
    assert auth_service.validate_username(" Admin.User ") == "admin.user"
    with pytest.raises(ValueError):
        auth_service.validate_username("a")
    with pytest.raises(ValueError):
        auth_service.validate_username("中文名")
    with pytest.raises(ValueError):
        auth_service.validate_password("short")
    with pytest.raises(ValueError):
        auth_service.validate_role("owner")


def test_create_authenticate_and_unique() -> None:
    suffix = uuid4().hex[:8]
    username = f"auth_{suffix}"
    user_ids: list = []
    try:
        with SessionLocal() as session, session.begin():
            user = auth_service.create_user(
                session,
                username=username,
                password="Password123",
                display_name="测试员",
                role="editor",
            )
            user_ids.append(user.id)
            assert user.username == username
            assert user.is_active is True
        with SessionLocal() as session, session.begin():
            assert auth_service.create_user(
                session,
                username=f"auth2_{suffix}",
                password="Password123",
                role="viewer",
            ).id
            user_ids.append(session.scalars(select(User).where(User.username == f"auth2_{suffix}")).one().id)
        with SessionLocal() as session, session.begin():
            with pytest.raises(ValueError, match="用户名已存在"):
                auth_service.create_user(
                    session, username=username, password="Password123", role="admin"
                )
        with SessionLocal() as session:
            assert auth_service.authenticate(session, username, "Password123") is not None
            assert auth_service.authenticate(session, username, "bad-password") is None
            assert auth_service.authenticate(session, "missing_user", "Password123") is None
    finally:
        _cleanup(user_ids, [])


def test_session_lifecycle_and_password_change_revokes() -> None:
    username = f"sess_{uuid4().hex[:8]}"
    user_ids: list = []
    try:
        with SessionLocal() as session, session.begin():
            user = auth_service.create_user(
                session, username=username, password="Password123", role="editor"
            )
            user_ids.append(user.id)
            token = auth_service.create_session(session, user)
        with SessionLocal() as session, session.begin():
            resolved = auth_service.resolve_session(session, token)
            assert resolved is not None and resolved[1].id == user_ids[0]
            assert auth_service.resolve_session(session, "not-a-token") is None

            # 手工把会话改成过期，确认 resolved 拒绝
            row = session.scalar(
                select(UserSession).where(UserSession.user_id == user_ids[0])
            )
            assert row is not None
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        with SessionLocal() as session:
            assert auth_service.resolve_session(session, token) is None

        with SessionLocal() as session, session.begin():
            token2 = auth_service.create_session(session, session.get(User, user_ids[0]))
        with SessionLocal() as session, session.begin():
            auth_service.revoke_session(session, token2)
        with SessionLocal() as session:
            assert auth_service.resolve_session(session, token2) is None

        with SessionLocal() as session, session.begin():
            token3 = auth_service.create_session(session, session.get(User, user_ids[0]))
            user = session.get(User, user_ids[0])
            auth_service.set_password(session, user, "NewPassword456")
            assert auth_service.verify_password(
                "NewPassword456", session.get(User, user_ids[0]).password_hash
            )
        with SessionLocal() as session:
            assert auth_service.resolve_session(session, token3) is None
    finally:
        _cleanup(user_ids, [])


def test_role_and_tender_visibility_pure() -> None:
    owner_a = uuid4()
    owner_b = uuid4()
    editor_a = auth_service.Actor(id=owner_a, username="a", display_name="A", role="editor")
    admin = auth_service.Actor(id=uuid4(), username="admin", display_name="管理员", role="admin")
    viewer = auth_service.Actor(id=uuid4(), username="view", display_name="访客", role="viewer")
    own = Tender(filename="own.pdf", owner_id=owner_a)
    legacy = Tender(filename="legacy.pdf", owner_id=None)
    other = Tender(filename="other.pdf", owner_id=owner_b)

    assert auth_service.can_access_tender(editor_a, own)
    assert auth_service.can_access_tender(editor_a, legacy)
    assert not auth_service.can_access_tender(editor_a, other)
    assert auth_service.can_access_tender(admin, other)
    assert auth_service.can_access_tender(viewer, other)
    assert auth_service.can_write(editor_a) and auth_service.can_write(admin)
    assert not auth_service.can_write(viewer)
    assert auth_service.can_write(None)


def test_audit_uses_current_actor() -> None:
    username = f"audit_{uuid4().hex[:8]}"
    user_ids: list = []
    try:
        with SessionLocal() as session, session.begin():
            user = auth_service.create_user(
                session, username=username, password="Password123", display_name="审计用户", role="editor"
            )
            user_ids.append(user.id)
        actor = auth_service.Actor(id=user_ids[0], username=username, display_name="审计用户", role="editor")
        ctx = auth_service.set_actor(actor)
        try:
            with SessionLocal() as session, session.begin():
                row = audit.record(session, "test.actor", object_type="test", object_id="1")
                assert row.actor_id == user_ids[0]
                assert row.actor_name == "审计用户"
        finally:
            auth_service.reset_actor(ctx)
        with SessionLocal() as session, session.begin():
            row = audit.record(session, "test.local", object_type="test", object_id="2")
            assert row.actor_name == "local" and row.actor_id is None
    finally:
        with SessionLocal() as session, session.begin():
            session.query(AuditLog).filter(AuditLog.action.in_(["test.actor", "test.local"])).delete()
        _cleanup(user_ids, [])


def test_usage_by_user_aggregation() -> None:
    username = f"usage_{uuid4().hex[:8]}"
    user_ids: list = []
    tender_ids: list = []
    try:
        with SessionLocal() as session, session.begin():
            user = auth_service.create_user(
                session, username=username, password="Password123", display_name="用量用户", role="editor"
            )
            user_ids.append(user.id)
            tender = Tender(filename=f"{username}.pdf", status="ready", meta={}, owner_id=user.id)
            session.add(tender)
            session.flush()
            tender_ids.append(tender.id)
            session.add(
                Run(
                    tender_id=tender.id,
                    stage="outline",
                    model="test-model",
                    prompt_tokens=120,
                    completion_tokens=80,
                    ms=450,
                    error=None,
                )
            )
        with SessionLocal() as session:
            data = usage.dashboard(session, 30)
        row = next(x for x in data["by_user"] if x["user_id"] == user_ids[0])
        assert row["display_name"] == "用量用户"
        assert row["calls"] == 1 and row["tokens"] == 200
    finally:
        _cleanup(user_ids, tender_ids)


def test_api_login_roles_and_project_ownership() -> None:
    suffix = uuid4().hex[:8]
    users: list = []
    extra_user_ids: list = []
    tender_ids: list = []
    try:
        try:
            with SessionLocal() as session, session.begin():
                admin = auth_service.create_user(
                    session, username=f"api_admin_{suffix}", password="Password123", role="admin", display_name="接口管理员"
                )
                editor = auth_service.create_user(
                    session, username=f"api_editor_{suffix}", password="Password123", role="editor", display_name="接口编辑"
                )
                viewer = auth_service.create_user(
                    session, username=f"api_viewer_{suffix}", password="Password123", role="viewer", display_name="接口访客"
                )
                users = [admin, editor, viewer]
                admin_tender = Tender(filename=f"admin_{suffix}.pdf", status="ready", meta={}, owner_id=admin.id)
                editor_tender = Tender(filename=f"editor_{suffix}.pdf", status="ready", meta={}, owner_id=editor.id)
                session.add_all([admin_tender, editor_tender])
                session.flush()
                tender_ids = [admin_tender.id, editor_tender.id]
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"PostgreSQL 不可用：{exc}")

        app = create_app()

        def logged_in(username: str) -> TestClient:
            client = TestClient(app)
            resp = client.post("/api/auth/login", json={"username": username, "password": "Password123"})
            assert resp.status_code == 200, resp.text
            assert resp.json()["authenticated"] is True
            return client

        # 未登录访问受保护接口
        anon = TestClient(app)
        assert anon.get("/api/tenders").status_code == 401
        assert anon.post("/api/auth/login", json={"username": f"api_admin_{suffix}", "password": "wrong"}).status_code == 401

        # 管理员：可看用户列表、可看全部项目、可创建用户
        c_admin = logged_in(f"api_admin_{suffix}")
        assert c_admin.get("/api/auth/me").json()["role"] == "admin"
        assert len(c_admin.get("/api/users").json()) >= 3
        names = {t["filename"] for t in c_admin.get("/api/tenders").json()}
        assert f"admin_{suffix}.pdf" in names and f"editor_{suffix}.pdf" in names

        created_resp = c_admin.post(
            "/api/users",
            json={
                "username": f"api_new_{suffix}",
                "password": "Password123",
                "display_name": "临时编辑",
                "role": "editor",
            },
        )
        assert created_resp.status_code == 201, created_resp.text
        created_user = created_resp.json()
        extra_user_ids.append(UUID(created_user["id"]))

        # 接口写操作的审计记录应带上真实操作人（上下文在中间件 → 同步路由中传递）
        audit_rows = c_admin.get("/api/audit", params={"action": "user.create", "limit": 20}).json()["items"]
        matched = next(
            row
            for row in audit_rows
            if row["object_id"] == created_user["id"] and row["detail"].get("username") == f"api_new_{suffix}"
        )
        assert matched["actor_id"] == str(users[0].id)
        assert matched["actor_name"] == "接口管理员"

        # 删除用户后名下项目转为未归属（FK ondelete SET NULL 生效）
        with SessionLocal() as session, session.begin():
            owned = Tender(
                filename=f"owned_{suffix}.pdf",
                status="uploaded",
                meta={},
                owner_id=UUID(created_user["id"]),
            )
            session.add(owned)
            session.flush()
            owned_id = owned.id
        tender_ids.append(owned_id)
        assert c_admin.delete(f"/api/users/{created_user['id']}").status_code == 204
        with SessionLocal() as session:
            assert session.get(Tender, owned_id).owner_id is None

        # 编辑者：不能管理用户；列表只含自己的与历史未归属项目；不能访问他人项目
        c_editor = logged_in(f"api_editor_{suffix}")
        assert c_editor.get("/api/users").status_code == 403
        assert c_editor.post(
            "/api/users",
            json={"username": f"api_denied_{suffix}", "password": "Password123", "role": "viewer"},
        ).status_code == 403
        editor_names = {t["filename"] for t in c_editor.get("/api/tenders").json()}
        assert f"editor_{suffix}.pdf" in editor_names
        assert f"admin_{suffix}.pdf" not in editor_names
        assert c_editor.get(f"/api/tenders/{tender_ids[0]}").status_code == 403
        assert c_editor.get(f"/api/tenders/{tender_ids[1]}").status_code == 200

        # 只读访客：GET 可用，写入 403（中间件在参数校验前就拦住）
        c_viewer = logged_in(f"api_viewer_{suffix}")
        assert c_viewer.get(f"/api/tenders/{tender_ids[0]}").status_code == 200
        assert c_viewer.post("/api/tenders", files={}).status_code == 403

        # 退出登录后会话失效
        assert c_viewer.post("/api/auth/logout").status_code == 200
        assert c_viewer.get("/api/tenders").status_code == 401
    finally:
        _cleanup([u.id for u in users] + extra_user_ids, tender_ids)


def test_clear_usage_and_audit_api() -> None:
    suffix = uuid4().hex[:8]
    action_name = f"test.cleanup.{suffix}"
    users: list = []
    tender_ids: list = []
    try:
        try:
            with SessionLocal() as session, session.begin():
                editor = auth_service.create_user(
                    session,
                    username=f"clean_editor_{suffix}",
                    password="Password123",
                    role="editor",
                    display_name="清理编辑",
                )
                viewer = auth_service.create_user(
                    session,
                    username=f"clean_viewer_{suffix}",
                    password="Password123",
                    role="viewer",
                    display_name="清理访客",
                )
                admin_user = auth_service.create_user(
                    session,
                    username=f"clean_admin_{suffix}",
                    password="Password123",
                    role="admin",
                    display_name="清理管理员",
                )
                users = [admin_user, editor, viewer]
                tender = Tender(
                    filename=f"clean_{suffix}.pdf", status="ready", meta={}, owner_id=editor.id
                )
                session.add(tender)
                session.flush()
                tender_ids = [tender.id]
                session.add_all(
                    [
                        Run(
                            tender_id=tender.id,
                            stage="outline",
                            model="test-model",
                            prompt_tokens=10,
                            completion_tokens=5,
                            ms=100,
                        ),
                        Run(
                            tender_id=tender.id,
                            stage="write",
                            model="test-model",
                            prompt_tokens=20,
                            completion_tokens=10,
                            ms=200,
                        ),
                    ]
                )
                audit.record(
                    session,
                    action_name,
                    tender_id=tender.id,
                    detail={"seq": 1},
                    actor_id=editor.id,
                    actor_name="清理编辑",
                )
                audit.record(
                    session,
                    action_name,
                    tender_id=tender.id,
                    detail={"seq": 2},
                    actor_id=editor.id,
                    actor_name="清理编辑",
                )
        except Exception as exc:  # noqa: BLE001
            pytest.skip(f"PostgreSQL 不可用：{exc}")

        app = create_app()

        def logged_in(username: str) -> TestClient:
            client = TestClient(app)
            resp = client.post(
                "/api/auth/login", json={"username": username, "password": "Password123"}
            )
            assert resp.status_code == 200, resp.text
            return client

        c_admin = logged_in(f"clean_admin_{suffix}")
        c_editor = logged_in(f"clean_editor_{suffix}")
        c_viewer = logged_in(f"clean_viewer_{suffix}")

        # 用量与审计仅管理员可见：viewer 与 editor 均不能查看或清理
        for client in (c_viewer, c_editor):
            assert client.get("/api/audit", params={"action": action_name}).status_code == 403
            assert client.get("/api/usage/summary").status_code == 403
            assert client.delete("/api/usage", params={"tender_id": str(tender_ids[0])}).status_code == 403
            assert client.delete("/api/audit", params={"action": action_name}).status_code == 403

        # 按动作筛选清理审计日志：只删目标动作，并追加一条 audit.clear 留痕
        before = c_admin.get("/api/audit", params={"action": action_name}).json()
        assert before["total"] == 2
        resp = c_admin.delete("/api/audit", params={"action": action_name})
        assert resp.status_code == 200, resp.text
        assert resp.json()["deleted"] == 2
        assert c_admin.get("/api/audit", params={"action": action_name}).json()["total"] == 0
        clear_rows = c_admin.get("/api/audit", params={"action": "audit.clear", "limit": 50}).json()["items"]
        matched = next(
            row
            for row in clear_rows
            if row["detail"].get("deleted") == 2
            and row["detail"].get("filters", {}).get("action") == action_name
        )
        assert matched["actor_id"] == str(users[0].id)
        assert matched["actor_name"] == "清理管理员"

        # 按项目清理用量记录：只删目标项目的 Run，并追加 usage.clear 留痕
        resp = c_admin.delete("/api/usage", params={"tender_id": str(tender_ids[0])})
        assert resp.status_code == 200, resp.text
        assert resp.json()["deleted"] == 2
        with SessionLocal() as session:
            assert session.query(Run).filter(Run.tender_id == tender_ids[0]).count() == 0
        usage_rows = c_admin.get("/api/audit", params={"action": "usage.clear", "limit": 50}).json()["items"]
        assert any(
            row["tender_id"] == str(tender_ids[0]) and row["detail"].get("deleted") == 2
            for row in usage_rows
        )
    finally:
        with SessionLocal() as session, session.begin():
            session.query(AuditLog).filter(AuditLog.action == action_name).delete()
            if tender_ids:
                session.query(AuditLog).filter(AuditLog.tender_id.in_(tender_ids)).delete()
            if users:
                session.query(AuditLog).filter(AuditLog.actor_id.in_([u.id for u in users])).delete()
        _cleanup([u.id for u in users], tender_ids)