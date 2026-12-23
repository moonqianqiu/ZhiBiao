"""worker：循环领取任务、跑流水线、写心跳。

单进程足够本地用；多开几个进程也安全，领取用 `FOR UPDATE SKIP LOCKED`。
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
from uuid import UUID

from app.config import get_settings
from app.core.db import SessionLocal
from app.core.models import Job, Tender, User
from app.review import reviewer as review_service
from app.services import audit, jobs, pipeline
from app.services import tenders as tender_admin
from app.services.auth import actor_from_user, reset_actor, set_actor

log = logging.getLogger("zhibiao.worker")
HEARTBEAT_SECONDS = 20


def default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


class Worker:
    def __init__(self, worker_id: str | None = None, poll_interval: float = 1.0) -> None:
        self.worker_id = worker_id or default_worker_id()
        self.poll_interval = poll_interval

    # ---- 单个任务 ---------------------------------------------------------
    def run_job(self, job_id: UUID) -> None:
        """按项目归属设置审计 actor，再执行任务；无归属（历史项目）落回 local。"""
        actor = None
        with SessionLocal() as session:
            job = session.get(Job, job_id)
            if job is not None and job.tender_id:
                tender = session.get(Tender, job.tender_id)
                if tender is not None and tender.owner_id:
                    owner = session.get(User, tender.owner_id)
                    if owner is not None:
                        actor = actor_from_user(owner)
        token = set_actor(actor)
        try:
            self._run_job(job_id)
        finally:
            reset_actor(token)

    def _run_job(self, job_id: UUID) -> None:
        cfg = get_settings()
        with SessionLocal() as session:
            job = session.get(Job, job_id)
            if job is None:
                return
            tender_id = job.tender_id
            kind = job.kind
            payload = job.payload or {}
            tender = session.get(Tender, tender_id) if tender_id else None
            pdf_path = tender_admin.pdf_path_for(tender, cfg)

        if tender_id is None:
            self._finish(job_id, None, "failed", "任务缺少 tender_id")
            return

        if kind in ("full", "ocr") and (pdf_path is None or not pdf_path.is_file()):
            self._finish(job_id, tender_id, "failed", "招标文件不存在或上传文件已丢失")
            return

        last_pct = [1]

        def report(pct: int, msg: str) -> None:
            last_pct[0] = int(pct)
            log.info("[%s] %s%% %s", str(job_id)[:8], pct, msg)
            with SessionLocal() as session, session.begin():
                if jobs.is_cancel_requested(session, job_id):
                    raise jobs.JobCancelled()
                jobs.heartbeat(session, job_id, pct)

        stop_hb = threading.Event()

        def heartbeat_loop() -> None:
            # 所有任务都可能卡在单个模型调用/导出渲染里，统一用后台心跳避免被误判为僵尸
            while not stop_hb.wait(HEARTBEAT_SECONDS):
                try:
                    with SessionLocal() as session, session.begin():
                        jobs.heartbeat(session, job_id, last_pct[0])
                except Exception:  # noqa: BLE001
                    log.debug("job heartbeat failed", exc_info=True)

        hb_thread = threading.Thread(
            target=heartbeat_loop, name=f"hb-{str(job_id)[:8]}", daemon=True
        )
        hb_thread.start()

        started = time.time()
        try:
            # 开工前先过一次取消检查：用户在任务启动瞬间点了停止，
            # 不该因为后续校验（如 LLM 未配置）失败而被记成 failed。
            report(1, "开始")
            if kind == "full":
                pipeline.run_full(tender_id, pdf_path, cfg, report)
            elif kind == "workflow":
                from app.agent.runner import run_workflow_job

                raw_run_id = str(payload.get("run_id") or "")
                if not raw_run_id:
                    raise RuntimeError("workflow 任务缺少 run_id")
                report(3, "AI 流程启动")
                run_workflow_job(UUID(raw_run_id), report)
            elif kind == "ocr":
                report(2, "检查 OCR 权限")
                pipeline.run_ocr(
                    tender_id,
                    pdf_path,
                    cfg,
                    report,
                    allow_ai_egress=bool(payload.get("allow_ai_egress")),
                )
            elif kind == "section":
                section_id = int(payload.get("section_id") or 0)
                if not section_id:
                    raise RuntimeError("section 任务缺少 section_id")
                report(10, f"重写第 {section_id} 章")
                pipeline.regenerate_section(tender_id, section_id, cfg)
                report(95, "重算检查")
            elif kind == "extract":
                module = str(payload.get("module") or "")
                if not module:
                    raise RuntimeError("extract 任务缺少 module")
                pipeline.rerun_extract(tender_id, module, cfg, report)
                report(95, "重算检查")
            elif kind == "review":
                report(4, "准备独立审查")
                review_service.run_review(tender_id, cfg, report)
                report(96, "保存审查结果")
            elif kind == "rewrite":
                report(5, "准备改写段落")
                result = pipeline.rewrite_block(tender_id, payload, cfg, report)
                with SessionLocal() as session, session.begin():
                    job_row = session.get(Job, job_id)
                    if job_row is not None:
                        job_row.payload = {
                            **(job_row.payload or {}),
                            "rewrite_id": result["rewrite_id"],
                        }
                    jobs.heartbeat(session, job_id, 98)
            elif kind == "export":
                with_toc = bool(payload.get("toc"))
                do_verify = bool(payload.get("verify"))
                with_checklist = bool(payload.get("checklist", True))
                report(5, "导出 docx")
                out = pipeline.export_out_path(tender_id)
                pipeline.export_tender(
                    tender_id,
                    out,
                    with_toc=with_toc,
                    verify=do_verify,
                    report=report,
                    with_checklist=with_checklist,
                )
                pipeline.record_export(tender_id, out, with_toc, do_verify, with_checklist)
                # 成品已落盘并登记，这里的取消请求不再生效：
                # 否则用户既拿不到成品，也没有一条成功的记录，比“取消没生效”更糟。
                with SessionLocal() as session, session.begin():
                    jobs.heartbeat(session, job_id, 95)
            else:
                raise RuntimeError(f"未知任务类型：{kind}")
        except jobs.JobCancelled:
            log.info("任务按请求中止 %s（kind=%s）", job_id, kind)
            self._finish(
                job_id, tender_id, "cancelled", None, touch_tender=kind == "full"
            )
            return
        except Exception as exc:  # noqa: BLE001 - worker 必须兜住所有异常
            log.exception("任务失败 %s", job_id)
            self._finish(
                job_id, tender_id, "failed", f"{type(exc).__name__}: {exc}", touch_tender=kind == "full"
            )
            return
        finally:
            stop_hb.set()
            if hb_thread is not None:
                hb_thread.join(timeout=1.0)

        self._finish(
            job_id,
            tender_id,
            "done",
            None,
            int((time.time() - started) * 1000),
            touch_tender=kind == "full",
        )
        log.info("任务完成 %s（%.1fs）", job_id, time.time() - started)

    def _finish(
        self,
        job_id: UUID,
        tender_id: UUID | None,
        status: str,
        error: str | None,
        elapsed_ms: int | None = None,
        touch_tender: bool = True,
    ) -> None:
        with SessionLocal() as session, session.begin():
            job = session.get(Job, job_id)
            kind = job.kind if job else "unknown"
            jobs.finish(session, job_id, status, error)
            audit.record(
                session,
                f"job.{status}",
                object_type="job",
                object_id=job_id,
                tender_id=tender_id,
                result="error" if status == "failed" else "ok",
                detail={
                    "kind": kind,
                    "elapsed_ms": elapsed_ms,
                    "error": (error or "")[:500] or None,
                },
            )
            if tender_id is None or not touch_tender:
                return
            tender = session.get(Tender, tender_id)
            if tender is None:
                return
            if status == "failed":
                tender.status = "failed"
                tender.meta = {**(tender.meta or {}), "error": (error or "")[:500], "failed_at": time.time()}
            elif status == "cancelled":
                # 整本流程被中途停止：回到“已上传”，重新拖入同一份 PDF 就能重跑
                tender.status = "uploaded"
                tender.meta = {**(tender.meta or {}), "cancelled_at": time.time()}
            elif elapsed_ms is not None:
                tender.meta = {**(tender.meta or {}), "run_ms": elapsed_ms}

    # ---- 循环 -------------------------------------------------------------
    def tick(self) -> bool:
        """领一条跑一条；没任务返回 False。"""
        with SessionLocal() as session, session.begin():
            reclaimed = jobs.reclaim_stale(session)
            if reclaimed:
                log.warning("回收僵尸任务 %d 条", reclaimed)
            job = jobs.claim_next(session, self.worker_id)
            job_id = job.id if job else None
            if job_id:
                log.info("领取任务 %s（kind=%s attempt=%s）", job_id, job.kind, job.attempt)

        if job_id is None:
            return False
        self.run_job(job_id)
        return True

    def run_forever(self, stop: threading.Event | None = None) -> None:
        log.info("worker 启动：%s", self.worker_id)
        while stop is None or not stop.is_set():
            try:
                if not self.tick():
                    time.sleep(self.poll_interval)
            except Exception:  # noqa: BLE001 - 循环不能因为一次异常退出
                log.exception("worker 循环异常")
                time.sleep(min(self.poll_interval * 5, 10))


def start_background(stop: threading.Event | None = None) -> threading.Thread:
    worker = Worker()
    thread = threading.Thread(target=worker.run_forever, args=(stop,), name="zhibiao-worker", daemon=True)
    thread.start()
    return thread
