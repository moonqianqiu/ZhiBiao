"""任务端点：查状态 + SSE 进度流。"""

from __future__ import annotations

import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.schemas import JobOut
from app.core.db import SessionLocal, get_session
from app.core.models import Job, Tender
from app.services import audit, auth as auth_service, jobs
from fastapi import Depends

router = APIRouter(prefix="/jobs", tags=["jobs"])

TERMINAL = ("done", "failed", "cancelled")


def _payload(job: Job) -> dict:
    return {
        "id": str(job.id),
        "tender_id": str(job.tender_id) if job.tender_id else None,
        "kind": job.kind,
        "payload": job.payload or {},
        "status": job.status,
        "progress": job.progress,
        "attempt": job.attempt,
        "error": job.error,
        "heartbeat_at": job.heartbeat_at.isoformat() if job.heartbeat_at else None,
    }


def _ensure_job_access(session: Session, job: Job) -> None:
    if job.tender_id is None:
        return
    tender = session.get(Tender, job.tender_id)
    if tender is not None and not auth_service.can_access_tender(
        auth_service.current_actor(), tender
    ):
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "无权访问其他人的项目"},
        )


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: UUID, session: Session = Depends(get_session)) -> JobOut:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    _ensure_job_access(session, job)
    return JobOut.model_validate(job)


@router.post("/{job_id}/cancel")
def cancel_job(job_id: UUID, session: Session = Depends(get_session)) -> dict:
    """取消任务：排队中的直接取消；运行中的置中止标记，worker 在阶段边界停下。"""
    job = session.get(Job, job_id)
    if job is not None:
        _ensure_job_access(session, job)
    status = jobs.request_cancel(session, job_id)
    if status == "missing":
        raise HTTPException(status_code=404, detail="任务不存在")
    audit.record(
        session,
        "job.cancel",
        object_type="job",
        object_id=job_id,
        tender_id=job.tender_id if job else None,
        detail={"status": status, "kind": job.kind if job else ""},
    )
    session.commit()
    return {
        "status": status,
        "cancelled": status == "cancelled",
        "cancelling": status == "running",
    }


@router.get("/{job_id}/events")
async def job_events(job_id: UUID, request: Request) -> StreamingResponse:
    with SessionLocal() as session:
        job = session.get(Job, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        _ensure_job_access(session, job)

    async def stream():
        last: str | None = None
        last_sent = asyncio.get_running_loop().time()
        while True:
            if await request.is_disconnected():
                break
            with SessionLocal() as session:
                job = session.get(Job, job_id)
                if job is None:
                    yield 'data: {"error": "任务不存在"}\n\n'
                    break
                data = _payload(job)
                status = job.status

            line = json.dumps(data, ensure_ascii=False)
            if line != last:
                yield f"data: {line}\n\n"
                last = line
                last_sent = asyncio.get_running_loop().time()
            elif asyncio.get_running_loop().time() - last_sent > 15:
                yield ": ping\n\n"  # 注释帧，防代理掐断空闲连接
                last_sent = asyncio.get_running_loop().time()
            if status in TERMINAL:
                break
            await asyncio.sleep(1)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
    )
