"""任务队列：原子领取、心跳、僵尸回收。

状态机：pending → running → done / failed / cancelled；running 可被请求取消（阶段边界生效）。
running 心跳超时回到 pending，重试次数用尽转 failed。
领取用 `FOR UPDATE SKIP LOCKED`，多个 worker 不会抢到同一条。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.models import Job

STALE_SECONDS = 90
MAX_ATTEMPTS = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(
    session: Session, tender_id: UUID | None, kind: str, payload: dict | None = None
) -> Job:
    job = Job(tender_id=tender_id, kind=kind, payload=payload or {}, status="pending")
    session.add(job)
    session.flush()
    return job


def claim_next(session: Session, worker_id: str) -> Job | None:
    """领取最早的一条 pending。行锁随调用方的事务释放。"""
    job_id = session.scalar(
        select(Job.id)
        .where(Job.status == "pending")
        .order_by(Job.created_at, Job.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job_id is None:
        return None

    job = session.get(Job, job_id)
    assert job is not None
    job.status = "running"
    job.locked_by = worker_id
    job.heartbeat_at = _now()
    job.attempt = (job.attempt or 0) + 1
    job.error = None
    session.flush()
    return job


def heartbeat(session: Session, job_id: UUID, progress: int | None = None) -> None:
    values: dict[str, object] = {"heartbeat_at": _now()}
    if progress is not None:
        values["progress"] = max(0, min(100, int(progress)))
    session.execute(update(Job).where(Job.id == job_id).values(**values))


def finish(session: Session, job_id: UUID, status: str, error: str | None = None) -> None:
    values: dict[str, object] = {"status": status, "heartbeat_at": _now()}
    if status == "done":
        values["progress"] = 100
    if error:
        values["error"] = error[:2000]
    session.execute(update(Job).where(Job.id == job_id).values(**values))


class JobCancelled(Exception):
    """worker 在阶段边界发现取消请求：抛这个让run_job 收尾成 cancelled。"""


def request_cancel(session: Session, job_id: UUID) -> str:
    """请求取消任务，返回任务当前状态（pending 立即变 cancelled；running 保持 running 但置标记）。

    - pending：直接改成 cancelled，谁也领不到；
    - running：只置 cancel_requested，worker 在下一个阶段边界停下来，status 之后变 cancelled；
    - 已结束的任务（done/failed/cancelled）：原样返回，不误导。
    """
    job = session.get(Job, job_id)
    if job is None:
        return "missing"
    if job.status == "pending":
        job.status = "cancelled"
        job.progress = 0
    elif job.status == "running":
        job.cancel_requested = True
    session.flush()
    return job.status


def is_cancel_requested(session: Session, job_id: UUID) -> bool:
    return bool(session.scalar(select(Job.cancel_requested).where(Job.id == job_id)))


def reclaim_stale(session: Session, stale_seconds: int = STALE_SECONDS) -> int:
    """把心跳超时的 running 任务放回队列；重试到上限的直接判失败。"""
    cutoff = _now() - timedelta(seconds=stale_seconds)
    jobs = session.scalars(
        select(Job).where(Job.status == "running", Job.heartbeat_at < cutoff).with_for_update(skip_locked=True)
    ).all()

    count = 0
    for job in jobs:
        job.locked_by = None
        job.heartbeat_at = None
        if (job.attempt or 0) >= MAX_ATTEMPTS:
            job.status = "failed"
            job.error = "任务超时且已达最大重试次数"
        else:
            job.status = "pending"
            job.progress = 0
        count += 1
    session.flush()
    return count
