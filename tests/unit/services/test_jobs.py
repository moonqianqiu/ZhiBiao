"""任务队列：原子领取、心跳、僵尸回收。用真实 PG，跑完清理。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from app.core.db import SessionLocal
from app.core.models import Job, Tender
from app.services import jobs


@pytest.fixture()
def tender_id():
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_jobs_{uuid4().hex}.pdf", status="uploaded", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    with SessionLocal() as session, session.begin():
        session.query(Job).filter(Job.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()


def test_claim_moves_pending_to_running(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "full")
        job_id = job.id

    with SessionLocal() as session, session.begin():
        claimed = jobs.claim_next(session, "worker-a")

    assert claimed is not None
    assert claimed.id == job_id
    assert claimed.status == "running"
    assert claimed.locked_by == "worker-a"
    assert claimed.attempt == 1
    assert claimed.heartbeat_at is not None


def test_two_workers_get_different_jobs(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        first = jobs.enqueue(session, tender_id, "full")
        second = jobs.enqueue(session, tender_id, "full")
        first_id, second_id = first.id, second.id

    with SessionLocal() as session, session.begin():
        a = jobs.claim_next(session, "worker-a")
    with SessionLocal() as session, session.begin():
        b = jobs.claim_next(session, "worker-b")

    assert {a.id, b.id} == {first_id, second_id}


def test_heartbeat_and_finish(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "full")
        job_id = job.id
    with SessionLocal() as session, session.begin():
        jobs.claim_next(session, "worker-a")

    with SessionLocal() as session, session.begin():
        jobs.heartbeat(session, job_id, 42)
        jobs.finish(session, job_id, "done")

    with SessionLocal() as session:
        got = session.get(Job, job_id)
        assert got is not None
        assert got.progress == 100
        assert got.status == "done"


def test_stale_running_goes_back_to_pending(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "full")
        job_id = job.id
    with SessionLocal() as session, session.begin():
        jobs.claim_next(session, "worker-a")

    with SessionLocal() as session, session.begin():
        stuck = session.get(Job, job_id)
        stuck.heartbeat_at = datetime.now(timezone.utc) - timedelta(minutes=10)

    with SessionLocal() as session, session.begin():
        count = jobs.reclaim_stale(session, stale_seconds=60)

    assert count >= 1
    with SessionLocal() as session:
        got = session.get(Job, job_id)
        assert got is not None
        assert got.status == "pending"
        assert got.locked_by is None


def test_stale_job_fails_after_max_attempts(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "full")
        job.status = "running"
        job.attempt = jobs.MAX_ATTEMPTS
        job.heartbeat_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        job_id = job.id

    with SessionLocal() as session, session.begin():
        jobs.reclaim_stale(session, stale_seconds=60)

    with SessionLocal() as session:
        got = session.get(Job, job_id)
        assert got is not None
        assert got.status == "failed"
        assert "重试" in (got.error or "")


def test_enqueue_keeps_payload(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "section", {"section_id": 7, "seq": 3})
        job_id = job.id

    with SessionLocal() as session:
        row = session.get(Job, job_id)
    assert row.kind == "section"
    assert row.payload == {"section_id": 7, "seq": 3}


def test_sse_payload_includes_job_payload(tender_id) -> None:
    from app.api.routes.jobs import _payload

    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "rewrite", {"section_id": 1, "rewrite_id": "r-1"})
        data = _payload(job)
    assert data["kind"] == "rewrite"
    assert data["payload"] == {"section_id": 1, "rewrite_id": "r-1"}


def test_cancel_pending_job_is_not_claimed(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "export")
        job_id = job.id

    with SessionLocal() as session, session.begin():
        assert jobs.request_cancel(session, job_id) == "cancelled"

    with SessionLocal() as session:
        assert session.get(Job, job_id).status == "cancelled"

    with SessionLocal() as session, session.begin():
        claimed = jobs.claim_next(session, "worker-a")
    assert claimed is None or claimed.id != job_id


def test_cancel_running_job_sets_flag(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "export")
        job_id = job.id
    with SessionLocal() as session, session.begin():
        jobs.claim_next(session, "worker-a")

    with SessionLocal() as session, session.begin():
        assert jobs.request_cancel(session, job_id) == "running"
        assert jobs.is_cancel_requested(session, job_id) is True

    with SessionLocal() as session:
        row = session.get(Job, job_id)
        assert row is not None
        assert row.status == "running"  # 真正停下来靠 worker 在阶段边界收尾
        assert row.cancel_requested is True


def test_cancel_done_job_keeps_status(tender_id) -> None:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, "export")
        job_id = job.id
    with SessionLocal() as session, session.begin():
        jobs.finish(session, job_id, "done")

    with SessionLocal() as session, session.begin():
        assert jobs.request_cancel(session, job_id) == "done"

    with SessionLocal() as session:
        row = session.get(Job, job_id)
    assert row.status == "done"
    assert row.cancel_requested is False


def test_cancel_missing_job(tender_id) -> None:
    with SessionLocal() as session:
        assert jobs.request_cancel(session, uuid4()) == "missing"
