"""运行中的任务：worker 在阶段边界按取消请求停下。用真实 PG，跑完清理。"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.core.db import SessionLocal
from app.core.models import Job, Tender
from app.services import jobs
from app.services.worker import Worker


@pytest.fixture()
def tender_id():
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_worker_cancel_{uuid4().hex}.pdf", status="ready", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    with SessionLocal() as session, session.begin():
        session.query(Job).filter(Job.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()


def _running_job(tender_id, kind: str, payload: dict) -> Job:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, kind, payload)
        job.status = "running"
        job.locked_by = "worker-test"
        job.cancel_requested = True
        session.flush()
        return job


def test_section_job_stops_at_first_stage(tender_id) -> None:
    job = _running_job(tender_id, "section", {"section_id": 7})

    Worker(worker_id="worker-test").run_job(job.id)

    with SessionLocal() as session:
        row = session.get(Job, job.id)
        assert row is not None
        assert row.status == "cancelled"


def test_done_job_ignores_late_cancel(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "export")
        job_id = job.id
        job.status = "running"
        job.locked_by = "worker-test"
        job.cancel_requested = True
        session.flush()

    Worker(worker_id="worker-test").run_job(job_id)

    with SessionLocal() as session:
        assert session.get(Job, job_id).status == "cancelled"


def test_full_cancel_returns_tender_to_uploaded(tender_id, tmp_path) -> None:
    pdf = tmp_path / "招标.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    with SessionLocal() as session, session.begin():
        tender = session.get(Tender, tender_id)
        tender.meta = {"pdf_path": str(pdf)}
        tender.status = "extracted"
        job = jobs.enqueue(session, tender_id, "full")
        job.status = "running"
        job.locked_by = "worker-test"
        job.cancel_requested = True
        job_id = job.id

    Worker(worker_id="worker-test").run_job(job_id)

    with SessionLocal() as session:
        assert session.get(Job, job_id).status == "cancelled"
        tender = session.get(Tender, tender_id)
        assert tender is not None
        assert tender.status == "uploaded"
        assert (tender.meta or {}).get("cancelled_at")
