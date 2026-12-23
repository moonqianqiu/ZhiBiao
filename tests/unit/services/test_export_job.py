"""导出任务：成品登记与下载端点的路径校验。用真实 PG，跑完清理。"""

from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.api.routes.tenders import export_docx, export_download
from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import Job, Tender
from app.services import pipeline


@pytest.fixture()
def tender_id():
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_export_{uuid4().hex}.pdf", status="uploaded", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    with SessionLocal() as session, session.begin():
        session.query(Job).filter(Job.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()


def test_record_export_writes_meta(tender_id) -> None:
    cfg = get_settings()
    cfg.ensure_dirs()
    out = cfg.export_dir / f"{tender_id}.docx"
    out.write_bytes(b"x" * 12)
    try:
        info = pipeline.record_export(tender_id, out, with_toc=True, verify=False)
        assert info["file"] == out.name
        assert info["filename"].endswith("_投标文件.docx")
        assert info["toc"] is True and info["verify"] is False
        assert info["size"] == 12

        with SessionLocal() as session:
            tender = session.get(Tender, tender_id)
            assert tender is not None
            stored = (tender.meta or {})["last_export"]
            assert stored["file"] == out.name
            assert stored["at"]
    finally:
        out.unlink(missing_ok=True)


def test_record_export_requires_tender(tender_id) -> None:
    cfg = get_settings()
    cfg.ensure_dirs()
    with pytest.raises(RuntimeError):
        pipeline.record_export(uuid4(), cfg.export_dir / "missing.docx")


def test_export_download_404_without_record(tender_id) -> None:
    with SessionLocal() as session:
        with pytest.raises(HTTPException) as excinfo:
            export_download(tender_id, session=session)
    assert excinfo.value.status_code == 404


def test_export_download_rejects_path_outside_dir(tender_id) -> None:
    cfg = get_settings()
    cfg.ensure_dirs()
    outside = cfg.export_dir.parent / "secret.docx"
    outside.write_bytes(b"secret")
    try:
        with SessionLocal() as session, session.begin():
            tender = session.get(Tender, tender_id)
            tender.meta = {"last_export": {"file": "../secret.docx"}}
        with SessionLocal() as session:
            with pytest.raises(HTTPException) as excinfo:
                export_download(tender_id, session=session)
        assert excinfo.value.status_code == 404
    finally:
        outside.unlink(missing_ok=True)


def test_sync_export_registers_history(tender_id, monkeypatch) -> None:
    """同步导出接口也要登记成品，否则导出历史与下载端点都看不到这份文件。"""
    cfg = get_settings()
    cfg.ensure_dirs()

    def fake_export(tid, out, **kwargs) -> None:
        Path(out).write_bytes(b"docx")

    monkeypatch.setattr(pipeline, "export_tender", fake_export)
    out_path = None
    try:
        with SessionLocal() as session:
            response = export_docx(
                tender_id, toc=False, verify=False, checklist=True, session=session
            )
        out_path = Path(response.path)
        assert out_path.is_file()
        with SessionLocal() as session:
            tender = session.get(Tender, tender_id)
            assert tender is not None
            assert (tender.meta or {})["last_export"]["file"] == out_path.name
    finally:
        if out_path is not None:
            out_path.unlink(missing_ok=True)
        for path in cfg.export_dir.glob(f"{tender_id}-*.docx"):
            path.unlink(missing_ok=True)
