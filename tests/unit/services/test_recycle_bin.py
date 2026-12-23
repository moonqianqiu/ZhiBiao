"""回收站：软删只打标记、文件原样保留；恢复回来；彻底删才清盘。用真实 PG。"""

from __future__ import annotations

import shutil
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import Job, Tender
from app.export.template_store import template_path
from app.services import pipeline
from app.services import tenders as admin


@pytest.fixture()
def tender_id():
    cfg = get_settings()
    cfg.ensure_dirs()
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_recycle_{uuid4().hex}.pdf", status="uploaded", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
            pdf = cfg.upload_dir / f"{tid}.pdf"
            pdf.write_bytes(b"%PDF-1.4 recycle")
            tender.meta = {"pdf_path": str(pdf), "size": 16}
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    with SessionLocal() as session, session.begin():
        session.query(Job).filter(Job.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()
    for path in cfg.export_dir.glob(f"{tid}-*.docx"):
        path.unlink(missing_ok=True)
    (cfg.upload_dir / f"{tid}.pdf").unlink(missing_ok=True)
    shutil.rmtree(cfg.upload_dir / "docs" / str(tid), ignore_errors=True)
    template_path(tid).unlink(missing_ok=True)
    shutil.rmtree(pipeline.artifacts_dir(tid), ignore_errors=True)


def _prepare(tender_id) -> tuple:
    cfg = get_settings()
    artifact = pipeline.artifacts_dir(tender_id) / "extract.json"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text('{"x": 1}', encoding="utf-8")
    export = cfg.export_dir / f"{tender_id}-20261214-120001.docx"
    export.write_bytes(b"x" * 32)
    template = template_path(tender_id)
    template.parent.mkdir(parents=True, exist_ok=True)
    template.write_bytes(b"PK")
    pdf = cfg.upload_dir / f"{tender_id}.pdf"
    return artifact, export, template, pdf


def _deleted_at(tender_id):
    with SessionLocal() as session:
        tender = session.get(Tender, tender_id)
        return None if tender is None else tender.deleted_at


def test_soft_delete_keeps_files_and_hides_from_list(tender_id) -> None:
    artifact, export, template, pdf = _prepare(tender_id)
    cfg = get_settings()
    docs = cfg.upload_dir / "docs" / str(tender_id)
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "澄清答疑.pdf").write_bytes(b"attachment")

    assert admin.soft_delete_tender(tender_id) is True
    assert _deleted_at(tender_id) is not None

    with SessionLocal() as session:
        visible = session.scalars(
            select(Tender).where(Tender.deleted_at.is_(None), Tender.id == tender_id)
        ).all()
        assert visible == []
    assert artifact.exists() and export.exists() and template.exists() and pdf.exists()
    assert docs.exists()
    assert admin.tender_disk_bytes(tender_id) > 0

    # 再删一次是幂等的 False，不会覆盖删除时间
    assert admin.soft_delete_tender(tender_id) is False


def test_restore_brings_it_back(tender_id) -> None:
    admin.soft_delete_tender(tender_id)
    assert admin.restore_tender(tender_id) is True
    assert _deleted_at(tender_id) is None
    # 不在回收站的项目不能再“恢复”
    assert admin.restore_tender(tender_id) is False


def test_soft_delete_refuses_when_job_running(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        session.add(Job(tender_id=tender_id, kind="full", status="running", payload={}))

    with pytest.raises(admin.TenderBusy):
        admin.soft_delete_tender(tender_id)
    assert _deleted_at(tender_id) is None


def test_purge_from_recycle_bin_clears_rows_and_files(tender_id) -> None:
    artifact, export, template, pdf = _prepare(tender_id)
    cfg = get_settings()
    docs = cfg.upload_dir / "docs" / str(tender_id)
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "澄清答疑.pdf").write_bytes(b"attachment")
    admin.soft_delete_tender(tender_id)
    with SessionLocal() as session, session.begin():
        session.add(Job(tender_id=tender_id, kind="full", status="done", payload={}))

    assert admin.purge_tender(tender_id) is True

    with SessionLocal() as session:
        assert session.get(Tender, tender_id) is None
        assert session.query(Job).filter(Job.tender_id == tender_id).count() == 0
    assert not artifact.exists() and not artifact.parent.exists()
    assert not export.exists() and not template.exists() and not pdf.exists()
    assert not docs.exists(), "彻底删除要连项目附件目录一起清掉"
