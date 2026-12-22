"""多用户权限、投标人资料多份化与模板归属回归测试。"""

from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

from docx import Document
from fastapi.testclient import TestClient

from app.api.routes import bidder
from app.core.db import SessionLocal
from app.core.models import AuditLog, BidderProfile, Tender, User, UserSession
from app.main import create_app
from app.services import auth as auth_service, bidder_profiles

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"


def _cleanup(user_ids: list, tender_ids: list, profile_ids: list) -> None:
    with SessionLocal() as session, session.begin():
        if tender_ids:
            session.query(Tender).filter(Tender.id.in_(tender_ids)).delete()
        if profile_ids:
            session.query(BidderProfile).filter(BidderProfile.id.in_(profile_ids)).delete()
        if user_ids:
            session.query(AuditLog).filter(AuditLog.actor_id.in_(user_ids)).delete()
            session.query(UserSession).filter(UserSession.user_id.in_(user_ids)).delete()
            session.query(User).filter(User.id.in_(user_ids)).delete()


def test_role_gates_docs_and_forbidden_modules() -> None:
    suffix = uuid4().hex[:8]
    user_ids: list = []
    try:
        with SessionLocal() as session, session.begin():
            admin = auth_service.create_user(
                session, username=f"gate_admin_{suffix}", password="Password123", role="admin", display_name="闸门管理员"
            )
            editor = auth_service.create_user(
                session, username=f"gate_editor_{suffix}", password="Password123", role="editor", display_name="闸门编辑"
            )
            viewer = auth_service.create_user(
                session, username=f"gate_viewer_{suffix}", password="Password123", role="viewer", display_name="闸门访客"
            )
            user_ids = [admin.id, editor.id, viewer.id]

        app = create_app()

        def logged_in(username: str) -> TestClient:
            client = TestClient(app)
            resp = client.post("/api/auth/login", json={"username": username, "password": "Password123"})
            assert resp.status_code == 200, resp.text
            return client

        c_admin = logged_in(f"gate_admin_{suffix}")
        c_editor = logged_in(f"gate_editor_{suffix}")
        c_viewer = logged_in(f"gate_viewer_{suffix}")

        # API 文档与管理员专属接口
        for path in ("/docs", "/openapi.json"):
            assert c_admin.get(path).status_code == 200
            assert c_editor.get(path).status_code == 403
            assert c_viewer.get(path).status_code == 403
        for path in ("/api/users", "/api/audit", "/api/usage/summary"):
            assert c_admin.get(path).status_code == 200
            assert c_editor.get(path).status_code == 403
            assert c_viewer.get(path).status_code == 403

        # editor 可以使用业务模块（项目、资料、模板、回收站）
        assert c_editor.get("/api/tenders").status_code == 200
        assert c_editor.get("/api/bidder/profiles").status_code == 200
        assert c_editor.get("/api/templates").status_code == 200
        assert c_editor.get("/api/tenders/recycle-bin").status_code == 200

        # viewer 只能读项目/体检，资料、模板、知识库、回收站全部拒绝
        assert c_viewer.get("/api/tenders").status_code == 200
        assert c_viewer.get("/api/bidcheck").status_code == 200
        for path in (
            "/api/bidder/profiles",
            "/api/templates",
            "/api/knowledge",
            "/api/tenders/recycle-bin",
        ):
            assert c_viewer.get(path).status_code == 403, path
        # viewer 可上传标书做体检（仅放行 POST /api/bidcheck，缺文件时应到表单校验而不是 403）
        assert c_viewer.post("/api/bidcheck").status_code == 422
        # 但其他写操作与删除体检记录仍拒绝
        assert c_viewer.post("/api/tenders").status_code == 403
        assert c_viewer.delete("/api/bidcheck/00000000-0000-0000-0000-000000000000").status_code == 403
    finally:
        _cleanup(user_ids, [], [])


def _login(app, username: str) -> TestClient:
    client = TestClient(app)
    resp = client.post("/api/auth/login", json={"username": username, "password": "Password123"})
    assert resp.status_code == 200, resp.text
    return client


def test_bidder_profiles_multi_owner_copy_bind_and_delete_guard(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        bidder, "get_settings", lambda: SimpleNamespace(bidder_stamp_dir=tmp_path)
    )
    monkeypatch.setattr(
        bidder_profiles, "get_settings", lambda: SimpleNamespace(bidder_stamp_dir=tmp_path)
    )
    suffix = uuid4().hex[:8]
    user_ids: list = []
    tender_ids: list = []
    profile_ids: list = []
    try:
        with SessionLocal() as session, session.begin():
            admin = auth_service.create_user(
                session, username=f"bp_admin_{suffix}", password="Password123", role="admin", display_name="资料管理员"
            )
            editor_a = auth_service.create_user(
                session, username=f"bp_a_{suffix}", password="Password123", role="editor", display_name="资料编辑A"
            )
            editor_b = auth_service.create_user(
                session, username=f"bp_b_{suffix}", password="Password123", role="editor", display_name="资料编辑B"
            )
            user_ids = [admin.id, editor_a.id, editor_b.id]
            actor_a_id, actor_b_id = editor_a.id, editor_b.id
            actor_b = auth_service.actor_from_user(editor_b)
            actor_admin = auth_service.actor_from_user(admin)

        app = create_app()
        c_admin = _login(app, f"bp_admin_{suffix}")
        c_a = _login(app, f"bp_a_{suffix}")
        c_b = _login(app, f"bp_b_{suffix}")

        # A 新建资料并填写公司名与印章
        created = c_a.post(
            "/api/bidder/profiles", json={"name": f"A资料_{suffix}", "company_name": f"甲公司{suffix}"}
        )
        assert created.status_code == 200, created.text
        profile_a = created.json()
        profile_ids.append(profile_a["id"])
        assert profile_a["owner_id"] == str(actor_a_id)
        assert profile_a["can_edit"] is True

        saved = c_a.put(
            f"/api/bidder?profile_id={profile_a['id']}",
            json={"company_name": f"甲公司{suffix}", "legal_rep": "张三"},
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["legal_rep"] == "张三"
        assert saved.json()["name"] == f"A资料_{suffix}"

        uploaded = c_a.post(
            f"/api/bidder/stamps?profile_id={profile_a['id']}",
            data={"kind": "company_seal", "name": "企业公章"},
            files={"file": ("seal.png", PNG, "image/png")},
        )
        assert uploaded.status_code == 200, uploaded.text
        assert len(uploaded.json()) == 1
        source_stamp_file = uploaded.json()[0]["file"]
        assert (tmp_path / source_stamp_file).is_file()

        # A 复制一份：文本字段沿用，印章独立文件、独立 id
        copied = c_a.post(
            f"/api/bidder/profiles/{profile_a['id']}/copy", json={"name": f"A副本_{suffix}"}
        )
        assert copied.status_code == 200, copied.text
        profile_a2 = copied.json()
        profile_ids.append(profile_a2["id"])
        assert profile_a2["id"] != profile_a["id"]
        assert profile_a2["company_name"] == f"甲公司{suffix}"
        assert profile_a2["owner_id"] == str(actor_a_id)
        copied_detail = c_a.get(f"/api/bidder?profile_id={profile_a2['id']}").json()
        assert copied_detail["legal_rep"] == "张三"
        assert len(copied_detail["stamps"]) == 1
        assert copied_detail["stamps"][0]["id"] != uploaded.json()[0]["id"]
        copied_stamp_file = copied_detail["stamps"][0]["file"]
        assert copied_stamp_file != source_stamp_file
        assert (tmp_path / copied_stamp_file).is_file()

        # A 重命名自己的资料
        renamed = c_a.patch(f"/api/bidder/profiles/{profile_a['id']}", json={"name": f"A改名_{suffix}"})
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["name"] == f"A改名_{suffix}"

        # B 可以看到 A 的资料，但只读；写接口拒绝
        listed = c_b.get("/api/bidder/profiles").json()
        item = next(x for x in listed if x["id"] == profile_a["id"])
        assert item["owner_id"] == str(actor_a_id)
        assert item["can_edit"] is False
        assert item["owner_name"] == "资料编辑A"
        detail_b = c_b.get(f"/api/bidder?profile_id={profile_a['id']}")
        assert detail_b.status_code == 200
        assert detail_b.json()["can_edit"] is False
        assert c_b.put(
            f"/api/bidder?profile_id={profile_a['id']}", json={"company_name": "篡改"}
        ).status_code == 403
        assert c_b.patch(f"/api/bidder/profiles/{profile_a['id']}", json={"name": "篡改"}).status_code == 403
        assert c_b.delete(f"/api/bidder/profiles/{profile_a['id']}").status_code == 403

        # B 复制 A 的资料后归 B 所有，可独立修改；删掉 B 的副本不影响 A 的印章文件
        b_copy = c_b.post(f"/api/bidder/profiles/{profile_a['id']}/copy", json={"name": f"B副本_{suffix}"})
        assert b_copy.status_code == 200, b_copy.text
        profile_b = b_copy.json()
        profile_ids.append(profile_b["id"])
        assert profile_b["owner_id"] == str(actor_b_id)
        assert profile_b["can_edit"] is True
        assert profile_b["company_name"] == f"甲公司{suffix}"
        b_detail = c_b.get(f"/api/bidder?profile_id={profile_b['id']}").json()
        b_stamp_file = b_detail["stamps"][0]["file"]
        assert b_stamp_file not in (source_stamp_file, copied_stamp_file)
        b_renamed = c_b.patch(f"/api/bidder/profiles/{profile_b['id']}", json={"name": f"B自己的_{suffix}"})
        assert b_renamed.status_code == 200
        assert c_b.delete(f"/api/bidder/profiles/{profile_b['id']}").status_code == 200
        assert (tmp_path / source_stamp_file).is_file()
        assert (tmp_path / copied_stamp_file).is_file()
        assert not (tmp_path / b_stamp_file).exists()
        profile_ids.remove(profile_b["id"])

        # 管理员可以改/删他人的资料
        assert c_admin.patch(f"/api/bidder/profiles/{profile_a2['id']}", json={"name": "管理员改名"}).status_code == 200

        # 绑定规则：editor 只能绑定自己名下资料，admin 可选全部
        with SessionLocal() as session:
            try:
                bidder_profiles.resolve_profile_for_bind(session, actor_b, profile_a["id"])
                raise AssertionError("editor B 不应能绑定 A 的资料")
            except PermissionError:
                pass
            assert bidder_profiles.resolve_profile_for_bind(session, actor_admin, profile_a["id"]).id == profile_a["id"]
            # 给 B 建一份自己的资料用于绑定
            own_b = bidder_profiles.copy_profile(session, session.get(BidderProfile, profile_a["id"]), actor_b_id, f"B绑定用_{suffix}")
            session.commit()
            profile_own_b_id = own_b.id
            profile_ids.append(profile_own_b_id)
            assert bidder_profiles.resolve_profile_for_bind(session, actor_b, own_b.id).id == own_b.id

            tender_b = Tender(
                filename=f"bind_b_{suffix}.pdf",
                status="uploaded",
                meta={},
                owner_id=actor_b_id,
                bidder_profile_id=own_b.id,
            )
            tender_a = Tender(
                filename=f"bind_a_{suffix}.pdf",
                status="uploaded",
                meta={},
                owner_id=actor_a_id,
                bidder_profile_id=profile_a["id"],
            )
            session.add_all([tender_b, tender_a])
            session.flush()
            tender_ids = [tender_b.id, tender_a.id]
            assert bidder_profiles.profile_for_tender(session, tender_b).id == own_b.id
            assert bidder_profiles.profile_for_tender(session, tender_a).id == profile_a["id"]
            session.commit()

        # 被项目引用的资料拒绝删除（409）；未被引用可删且清掉印章文件
        blocked = c_b.delete(f"/api/bidder/profiles/{profile_own_b_id}")
        assert blocked.status_code == 409, blocked.text
        # A 的副本也未被引用，A 删除后应清理其独立印章文件
        assert c_a.delete(f"/api/bidder/profiles/{profile_a2['id']}").status_code == 200
        assert not (tmp_path / copied_stamp_file).exists()
        assert (tmp_path / source_stamp_file).is_file()
        profile_ids.remove(profile_a2["id"])
    finally:
        _cleanup(user_ids, tender_ids, profile_ids)


def test_builtin_default_profile_is_fixed_first_but_content_editable() -> None:
    suffix = uuid4().hex[:8]
    user_ids: list = []
    profile_ids: list = []
    created_default = False
    try:
        with SessionLocal() as session, session.begin():
            admin = auth_service.create_user(
                session, username=f"def_admin_{suffix}", password="Password123", role="admin", display_name="默认资料管理员"
            )
            editor = auth_service.create_user(
                session, username=f"def_editor_{suffix}", password="Password123", role="editor", display_name="默认资料编辑"
            )
            user_ids = [admin.id, editor.id]
            default_row = session.get(BidderProfile, bidder_profiles.DEFAULT_PROFILE_ID)
            if default_row is None:
                session.add(
                    BidderProfile(
                        id=bidder_profiles.DEFAULT_PROFILE_ID,
                        name=bidder_profiles.DEFAULT_NAME,
                        company_name="内置默认公司",
                        owner_id=admin.id,
                    )
                )
                created_default = True

        app = create_app()
        c_admin = _login(app, f"def_admin_{suffix}")
        c_editor = _login(app, f"def_editor_{suffix}")

        listed = c_admin.get("/api/bidder/profiles").json()
        first = listed[0]
        assert first["id"] == bidder_profiles.DEFAULT_PROFILE_ID
        assert first["name"] == "默认投标人资料"
        assert first["is_default"] is True
        assert first["can_edit"] is True

        # 新建的普通资料 id 更大，也排在默认资料后面
        created = c_admin.post("/api/bidder/profiles", json={"name": f"普通资料_{suffix}"})
        assert created.status_code == 200, created.text
        profile_ids.append(created.json()["id"])
        listed_again = c_admin.get("/api/bidder/profiles").json()
        assert listed_again[0]["id"] == 1
        assert listed_again[0]["is_default"] is True

        # 不能改名、不能删除；管理员和编辑者都被拒绝
        for client, expected in ((c_admin, 400), (c_editor, 403)):
            resp = client.patch("/api/bidder/profiles/1", json={"name": "篡改默认名称"})
            assert resp.status_code == expected, resp.text
            resp = client.delete("/api/bidder/profiles/1")
            assert resp.status_code == expected, resp.text

        # 内容仍可修改，且名称固定为默认投标人资料
        detail = c_admin.get("/api/bidder?profile_id=1").json()
        assert detail["name"] == "默认投标人资料"
        assert detail["is_default"] is True
        saved = c_admin.put("/api/bidder?profile_id=1", json=detail)
        assert saved.status_code == 200, saved.text
        assert saved.json()["name"] == "默认投标人资料"
        assert saved.json()["is_default"] is True
        with SessionLocal() as session:
            row = session.get(BidderProfile, 1)
            assert row is not None and row.name == "默认投标人资料"

        # 编辑者可见默认资料（只读可复制），列表里仍排第一
        editor_list = c_editor.get("/api/bidder/profiles").json()
        assert editor_list[0]["id"] == 1
        assert editor_list[0]["is_default"] is True
        assert editor_list[0]["can_edit"] is False
    finally:
        with SessionLocal() as session, session.begin():
            if profile_ids:
                session.query(BidderProfile).filter(BidderProfile.id.in_(profile_ids)).delete()
            if created_default:
                session.query(BidderProfile).filter(BidderProfile.id == 1).delete()
        _cleanup(user_ids, [], [])


def test_template_ownership_copy_and_owner_default() -> None:
    suffix = uuid4().hex[:8]
    user_ids: list = []
    created_template_ids: list[str] = []
    try:
        with SessionLocal() as session, session.begin():
            admin = auth_service.create_user(
                session, username=f"tpl_admin_{suffix}", password="Password123", role="admin", display_name="模板管理员"
            )
            editor_a = auth_service.create_user(
                session, username=f"tpl_a_{suffix}", password="Password123", role="editor", display_name="模板编辑A"
            )
            editor_b = auth_service.create_user(
                session, username=f"tpl_b_{suffix}", password="Password123", role="editor", display_name="模板编辑B"
            )
            user_ids = [admin.id, editor_a.id, editor_b.id]
            actor_a_id = editor_a.id
            actor_b_id = editor_b.id

        app = create_app()
        c_admin = _login(app, f"tpl_admin_{suffix}")
        c_a = _login(app, f"tpl_a_{suffix}")
        c_b = _login(app, f"tpl_b_{suffix}")

        items = c_a.get("/api/templates").json()["items"]
        default_item = next((x for x in items if x.get("is_default")), None)
        if default_item is None:
            # CI 使用全新数据库与 data 目录，模板库初始为空：先上传一份默认模板，
            # 让本测试不依赖本机历史数据。
            buf = BytesIO()
            Document().save(buf)
            created = c_admin.post(
                "/api/templates",
                files={
                    "file": (
                        "ci-default.docx",
                        buf.getvalue(),
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    )
                },
                data={"name": f"CI默认模板_{suffix}", "bid_mode": "both", "is_default": "true"},
            )
            assert created.status_code == 200, created.text
            default_item = created.json()
            created_template_ids.append(default_item["id"])
        default_id = default_item["id"]
        assert default_item["can_edit"] is False or default_item["owner_id"] != str(actor_a_id)

        # A 复制系统模板为自己所有
        resp = c_a.post(f"/api/templates/{default_id}/copy", json={"name": f"A模板_{suffix}"})
        assert resp.status_code == 200, resp.text
        tpl_a = resp.json()
        created_template_ids.append(tpl_a["id"])
        assert tpl_a["owner_id"] == str(actor_a_id)
        assert tpl_a["owner_name"] == "模板编辑A"
        assert tpl_a["can_edit"] is True
        assert tpl_a["is_default"] is False

        # B 可查看/复制 A 的模板，但不能改/删
        b_view = c_b.get("/api/templates").json()["items"]
        entry = next(x for x in b_view if x["id"] == tpl_a["id"])
        assert entry["can_edit"] is False
        assert entry["owner_name"] == "模板编辑A"
        assert c_b.patch(f"/api/templates/{tpl_a['id']}", json={"name": "篡改"}).status_code == 403
        assert c_b.delete(f"/api/templates/{tpl_a['id']}").status_code == 403

        # A 可改自己的模板并设为个人默认
        resp = c_a.patch(f"/api/templates/{tpl_a['id']}", json={"name": f"A模板改名_{suffix}", "is_default": True})
        assert resp.status_code == 200, resp.text
        assert resp.json()["name"] == f"A模板改名_{suffix}"
        assert resp.json()["is_default"] is True

        # B 复制 A 的模板 → 归 B，可修改；A 的默认互斥只影响 A 自己
        resp = c_b.post(f"/api/templates/{tpl_a['id']}/copy", json={"name": f"B模板_{suffix}"})
        assert resp.status_code == 200, resp.text
        tpl_b = resp.json()
        created_template_ids.append(tpl_b["id"])
        assert tpl_b["owner_id"] == str(actor_b_id)
        assert tpl_b["can_edit"] is True
        assert tpl_b["is_default"] is False
        assert c_b.patch(f"/api/templates/{tpl_b['id']}", json={"name": f"B模板改名_{suffix}"}).status_code == 200

        # A 再复制一份，把新的一份也设为默认 → A 名下只有一份默认，B 的默认不受影响
        resp = c_a.post(f"/api/templates/{tpl_a['id']}/copy", json={"name": f"A模板2_{suffix}"})
        assert resp.status_code == 200
        tpl_a2 = resp.json()
        created_template_ids.append(tpl_a2["id"])
        assert c_a.patch(f"/api/templates/{tpl_a2['id']}", json={"is_default": True}).status_code == 200
        all_items = c_admin.get("/api/templates").json()["items"]
        a_defaults = [x for x in all_items if x["owner_id"] == str(actor_a_id) and x.get("is_default")]
        assert len(a_defaults) == 1 and a_defaults[0]["id"] == tpl_a2["id"]
        b_defaults = [x for x in all_items if x["owner_id"] == str(actor_b_id) and x.get("is_default")]
        assert len(b_defaults) == 0

        # 管理员可以改/删他人模板
        assert c_admin.patch(f"/api/templates/{tpl_b['id']}", json={"name": "管理员改B模板"}).status_code == 200
        assert c_admin.delete(f"/api/templates/{tpl_b['id']}").status_code == 200
        created_template_ids.remove(tpl_b["id"])
    finally:
        # 通过测试管理员账号清理已创建的模板，保证 index.json 与文件都恢复
        if created_template_ids:
            app = create_app()
            c_tmp = TestClient(app)
            login = c_tmp.post(
                "/api/auth/login",
                json={"username": f"tpl_admin_{suffix}", "password": "Password123"},
            )
            assert login.status_code == 200, login.text
            for tid in list(created_template_ids):
                resp = c_tmp.delete(f"/api/templates/{tid}")
                assert resp.status_code == 200, resp.text
        _cleanup(user_ids, [], [])