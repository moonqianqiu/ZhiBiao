"""投标人盖章模板：上传/覆盖、删除与图片读取。"""

from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import HTTPException, UploadFile

from app.api.routes import bidder
from app.core.db import SessionLocal
from app.core.models import BidderProfile
from app.services import auth as auth_service

PNG = b"\x89PNG\r\n\x1a\n" + b"fake-png-body"


@pytest.fixture(autouse=True)
def _admin_actor():
    """路由函数直接调用时没有中间件注入身份，这里显式给管理员上下文。"""
    token = auth_service.set_actor(
        auth_service.Actor(id=None, username="admin", display_name="系统管理员", role="admin")
    )
    yield
    auth_service.reset_actor(token)


def _upload(data: bytes, filename: str, **fields) -> UploadFile:
    return UploadFile(filename=filename, file=BytesIO(data), headers=None)


def test_upload_replace_delete_stamp(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        bidder,
        "get_settings",
        lambda: type("S", (), {"bidder_stamp_dir": tmp_path})(),
    )
    with SessionLocal() as session:
        row = session.get(BidderProfile, 1)
        original = list(row.stamps or []) if row is not None else None
    # 临时清空演示数据，测试结束后原样恢复（不删除演示图片文件）
    with SessionLocal() as session, session.begin():
        row = session.get(BidderProfile, 1)
        if row is not None:
            row.stamps = []
    try:
        with SessionLocal() as session:
            first = asyncio.run(
                bidder.upload_stamp(
                    file=_upload(PNG, "seal.png"),
                    kind="company_seal",
                    name="企业公章",
                    height_cm=None,
                    session=session,
                )
            )
            assert len(first) == 1
            assert first[0].kind == "company_seal"
            assert first[0].name == "企业公章"
            assert first[0].height_cm == pytest.approx(2.4)
            first_file = tmp_path / first[0].file
            assert first_file.is_file()

            # 同 kind 覆盖旧图，旧文件被清理
            second = asyncio.run(
                bidder.upload_stamp(
                    file=_upload(PNG, "seal2.png"),
                    kind="company_seal",
                    name="",
                    height_cm=2.8,
                    session=session,
                )
            )
            assert len(second) == 1
            assert second[0].id != first[0].id
            assert second[0].height_cm == pytest.approx(2.8)
            assert not first_file.exists()
            assert (tmp_path / second[0].file).is_file()

            # 另一种 kind 独立保存
            third = asyncio.run(
                bidder.upload_stamp(
                    file=_upload(PNG, "sign.png"),
                    kind="authorized_sign",
                    name="授权代表签字",
                    height_cm=None,
                    session=session,
                )
            )
            assert {s.kind for s in third} == {"company_seal", "authorized_sign"}
            sign_stamp = next(s for s in third if s.kind == "authorized_sign")

            resp = bidder.get_stamp_image(sign_stamp.id, session=session)
            assert resp.media_type == "image/png"
            assert Path(resp.path) == tmp_path / sign_stamp.file

            rest = bidder.delete_stamp(sign_stamp.id, session=session)
            assert [s.kind for s in rest] == ["company_seal"]
            assert not (tmp_path / sign_stamp.file).exists()
            with pytest.raises(HTTPException) as exc:
                bidder.delete_stamp(sign_stamp.id, session=session)
            assert exc.value.status_code == 404
    finally:
        with SessionLocal() as session, session.begin():
            row = session.get(BidderProfile, 1)
            if row is not None:
                if original is None:
                    row.stamps = []
                else:
                    row.stamps = original


def test_upload_rejects_unknown_kind_and_non_image(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(
        bidder,
        "get_settings",
        lambda: type("S", (), {"bidder_stamp_dir": tmp_path})(),
    )
    with SessionLocal() as session:
        with pytest.raises(HTTPException) as exc:
            asyncio.run(
                bidder.upload_stamp(
                    file=_upload(PNG, "seal.png"),
                    kind="unknown",
                    name="",
                    height_cm=None,
                    session=session,
                )
            )
        assert exc.value.status_code == 400
        with pytest.raises(HTTPException) as exc:
            asyncio.run(
                bidder.upload_stamp(
                    file=_upload(b"plain text", "seal.png"),
                    kind="company_seal",
                    name="",
                    height_cm=None,
                    session=session,
                )
            )
        assert exc.value.status_code == 400
    assert list(tmp_path.iterdir()) == []