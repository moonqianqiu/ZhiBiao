"""worker：文件缺失保护、旧项目路径回退与非 workflow 任务的后台心跳。用真实 PG，跑完清理。"""

from __future__ import annotations

import threading
from uuid import uuid4

import pytest

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import Job, Tender
from app.services import jobs, pipeline
from app.services import worker as worker_module
from app.services.worker import Worker


@pytest.fixture()
def tender_id():
    try:
        with SessionLocal() as session, session.begin():
            tender = Tender(filename=f"test_worker_{uuid4().hex}.pdf", status="ready", meta={})
            session.add(tender)
            session.flush()
            tid = tender.id
    except Exception as exc:  # noqa: BLE001 - 没起 PG 时跳过
        pytest.skip(f"PostgreSQL 不可用：{exc}")

    yield tid

    cfg = get_settings()
    with SessionLocal() as session, session.begin():
        session.query(Job).filter(Job.tender_id == tid).delete()
        session.query(Tender).filter(Tender.id == tid).delete()
    (cfg.upload_dir / f"{tid}.pdf").unlink(missing_ok=True)


def _running_job(tender_id, kind: str, payload: dict | None = None) -> Job:
    with SessionLocal() as session, session.begin():
        job = jobs.enqueue(session, tender_id, kind, payload or {})
        job.status = "running"
        job.locked_by = "worker-test"
        session.flush()
        return job


def test_full_job_with_missing_pdf_path_fails_fast(tender_id, monkeypatch) -> None:
    """meta 里没有 pdf_path 时不能把空字符串当成当前目录继续跑流水线。"""
    job = _running_job(tender_id, "full")
    called: list[object] = []
    monkeypatch.setattr(pipeline, "run_full", lambda *a, **k: called.append((a, k)))

    Worker(worker_id="worker-test").run_job(job.id)

    with SessionLocal() as session:
        row = session.get(Job, job.id)
        assert row is not None
        assert row.status == "failed"
        assert "招标文件不存在" in (row.error or "")
    assert called == []


def test_full_job_falls_back_to_default_upload_path(tender_id, monkeypatch) -> None:
    """旧项目 meta 没记 pdf_path，但 upload_dir/{id}.pdf 存在时仍应正常执行。"""
    cfg = get_settings()
    cfg.ensure_dirs()
    pdf = cfg.upload_dir / f"{tender_id}.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    job = _running_job(tender_id, "full")
    called: list[object] = []
    monkeypatch.setattr(pipeline, "run_full", lambda *a, **k: called.append(a))

    Worker(worker_id="worker-test").run_job(job.id)

    with SessionLocal() as session:
        row = session.get(Job, job.id)
        assert row is not None and row.status == "done"
    assert len(called) == 1


def test_non_workflow_job_keeps_heartbeat_while_running(tender_id, monkeypatch) -> None:
    """非 workflow 的慢任务也要有后台心跳，避免 90 秒后被其它 worker 当僵尸回收。"""
    job = _running_job(tender_id, "section", {"section_id": 1})
    hb_seen = threading.Event()
    original_heartbeat = jobs.heartbeat

    def spy(session, job_id, progress=None):
        if threading.current_thread().name.startswith("hb-"):
            hb_seen.set()
        return original_heartbeat(session, job_id, progress)

    def slow_regenerate(*args, **kwargs) -> None:
        assert hb_seen.wait(1.0), "section 任务运行期间没有收到后台心跳"

    monkeypatch.setattr(jobs, "heartbeat", spy)
    monkeypatch.setattr(worker_module, "HEARTBEAT_SECONDS", 0.01)
    monkeypatch.setattr(pipeline, "regenerate_section", slow_regenerate)

    Worker(worker_id="worker-test").run_job(job.id)

    with SessionLocal() as session:
        row = session.get(Job, job.id)
        assert row is not None and row.status == "done"