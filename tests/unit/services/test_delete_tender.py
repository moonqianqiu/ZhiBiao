"""彻底删除（purge）：行、任务、磁盘产物一起清；有任务在跑时拒绝。用真实 PG，跑完清理。"""

from __future__ import annotations

import shutil
from uuid import uuid4

import pytest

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
            tender = Tender(filename=f"test_delete_{uuid4().hex}.pdf", status="uploaded", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
            pdf = cfg.upload_dir / f"{tid}.pdf"
            pdf.write_bytes(b"%PDF-1.4")
            tender.meta = {"pdf_path": str(pdf), "size": 9}
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    # 保险：断言失败也把残留清掉
    with SessionLocal() as session, session.begin():
        session.query(Job).filter(Job.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()
    for path in cfg.export_dir.glob(f"{tid}-*.docx"):
        path.unlink(missing_ok=True)
    (cfg.upload_dir / f"{tid}.pdf").unlink(missing_ok=True)
    shutil.rmtree(cfg.upload_dir / "docs" / str(tid), ignore_errors=True)
    template_path(tid).unlink(missing_ok=True)
    shutil.rmtree(pipeline.artifacts_dir(tid), ignore_errors=True)


def _prepare_artifacts(tender_id) -> tuple:
    cfg = get_settings()
    artifact = pipeline.artifacts_dir(tender_id) / "extract.json"
    artifact.parent.mkdir(parents=True, exist_ok=True)
    artifact.write_text("{}", encoding="utf-8")
    export = cfg.export_dir / f"{tender_id}-20261214-120000.docx"
    export.write_bytes(b"x")
    template = template_path(tender_id)
    template.parent.mkdir(parents=True, exist_ok=True)
    template.write_bytes(b"PK")
    pdf = cfg.upload_dir / f"{tender_id}.pdf"
    return artifact, export, template, pdf


def test_delete_removes_rows_and_files(tender_id) -> None:
    artifact, export, template, pdf = _prepare_artifacts(tender_id)
    cfg = get_settings()
    docs = cfg.upload_dir / "docs" / str(tender_id)
    docs.mkdir(parents=True, exist_ok=True)
    (docs / "附件.pdf").write_bytes(b"attachment")
    with SessionLocal() as session, session.begin():
        job = Job(tender_id=tender_id, kind="full", status="done", payload={})
        session.add(job)

    assert admin.purge_tender(tender_id) is True

    with SessionLocal() as session:
        assert session.get(Tender, tender_id) is None
        assert session.query(Job).filter(Job.tender_id == tender_id).count() == 0
    assert not artifact.exists() and not artifact.parent.exists()
    assert not export.exists()
    assert not template.exists()
    assert not pdf.exists()
    assert not docs.exists()


def test_delete_missing_returns_false() -> None:
    assert admin.purge_tender(uuid4()) is False


def test_delete_refuses_when_job_running(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        session.add(Job(tender_id=tender_id, kind="full", status="running", payload={}))

    with pytest.raises(admin.TenderBusy):
        admin.purge_tender(tender_id)

    with SessionLocal() as session:
        assert session.get(Tender, tender_id) is not None
