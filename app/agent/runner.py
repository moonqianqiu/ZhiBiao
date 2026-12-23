"""工作流主控：准备 → 写作 → 检查 → 独立审查 → 主 Agent 动态调度（修复/续轮/待人工/定稿）。

子 Agent 在受控预算内可调用只读工具核对台账与章节；流程推进、自动续轮、预算、中断与恢复都在这里。"""

from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import select

from app.agent import context, fix, orchestrator, review, rule_findings, store, write
from app.config import Settings, get_settings
from app.core import repo
from app.core.db import SessionLocal
from app.core.models import (
    AgentFinding,
    Section,
    Tender,
    TenderFact,
)
from app.extraction import extract_all
from app.generation.blocks import split_paragraphs
from app.generation.commitments import (
    FALLBACK_WARNING,
    ensure_commitment_clauses,
    extract_fact_values,
    is_commitment_carrier,
)
from app.llm.client import LLMClient
from app.outline import build_outline
from app.outline.builder import ScoreItemBrief
from app.outline.forms import FormItem
from app.parsing import parse_tender
from app.parsing.dto import ParsedTender
from app.services import bidder_checklist, clarify, fill, jobs, knowledge, ocr, pipeline
from app.services import tenders as tender_admin
from app.services.placeholders import find_placeholders

log = logging.getLogger("zhibiao.agent.runner")

TERMINAL_STATUSES = ("awaiting_user", "awaiting_export", "failed", "cancelled")
PHASE_LABELS = {
    "preparing": "准备台账与大纲",
    "planning": "规划写作",
    "writing": "章节写作",
    "checking": "规则检查",
    "reviewing": "独立审查",
    "fixing": "自动修复",
    "rechecking": "复核与验证",
    "routing": "主 Agent 动态调度",
    "finalizing": "定稿检查",
}


class OcrRequired(RuntimeError):
    def __init__(self, message: str, payload: dict[str, Any] | None = None):
        super().__init__(message)
        self.payload = payload or {}


def _noop_report(pct: float, msg: str) -> None:
    return None


class WorkflowRunner:
    def __init__(self, cfg: Settings | None = None, report: Callable[[float, str], None] | None = None):
        self.cfg = cfg or get_settings()
        self.report = report or _noop_report

    # ------------------------------------------------------------------ 入口
    def run(self, run_id: UUID) -> None:
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None or run.status in TERMINAL_STATUSES:
                return
            if run.status == "cancelled":
                return
            state = dict(run.state or {})
            state["segment_started_at"] = time.time()
            run.state = state
            run.status = "running"
            run.pause_reason = None
            run.paused_at = None
            store.add_event(
                session,
                run.id,
                "run_resumed" if run.iteration or run.phase not in ("preparing", "") and state.get("_touched") else "run_started",
                "AI 流程继续执行" if state.get("_touched") else "AI 流程开始",
                {"phase": run.phase or "preparing", "mode": run.mode},
            )
            state["_touched"] = True
            run.state = state
            tender_id = run.tender_id
            store.sync_meta(session, run)
        usage = store.RunUsage(run_id, tender_id)
        try:
            self._loop(run_id, usage)
        except jobs.JobCancelled:
            with SessionLocal() as session, session.begin():
                run = session.get(store.WorkflowRun, run_id)
                if run is not None and run.status not in ("awaiting_export", "failed"):
                    run.status = "cancelled"
                    run.pause_reason = "用户取消"
                    run.finished_at = store.utcnow()
                    store.add_event(session, run.id, "run_cancelled", "AI 流程已取消", level="warn")
                    store.sync_meta(session, run)
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("workflow run %s failed", run_id)
            with SessionLocal() as session, session.begin():
                run = session.get(store.WorkflowRun, run_id)
                if run is not None:
                    run.status = "failed"
                    run.pause_reason = f"agent_error: {exc}"
                    run.summary = f"AI 流程异常中断：{exc}"
                    run.finished_at = store.utcnow()
                    store.add_event(session, run.id, "run_failed", f"AI 流程异常：{exc}", level="error")
                    store.sync_meta(session, run)
            raise
        finally:
            self._close_segment(run_id)

    def _close_segment(self, run_id: UUID) -> None:
        try:
            with SessionLocal() as session, session.begin():
                run = session.get(store.WorkflowRun, run_id)
                if run is None:
                    return
                state = dict(run.state or {})
                started_at = state.get("segment_started_at")
                if started_at:
                    previous = float(state.get("active_wall_seconds") or 0)
                    state["active_wall_seconds"] = round(previous + max(0.0, time.time() - float(started_at)), 1)
                    state["segment_started_at"] = None
                    run.state = state
        except Exception:  # noqa: BLE001
            log.debug("close segment failed", exc_info=True)

    def _loop(self, run_id: UUID, usage: store.RunUsage) -> None:
        while True:
            self.report(5, "AI 流程运行中")
            with SessionLocal() as session:
                run = session.get(store.WorkflowRun, run_id)
                if run is None or run.status in TERMINAL_STATUSES or run.status == "cancelled":
                    return
                phase = run.phase or "preparing"
                budget = dict(run.budget or {})
                state = dict(run.state or {})
                usage_snapshot = dict(run.usage or {})
                wall = float(state.get("active_wall_seconds") or 0) + max(
                    0.0, time.time() - float(state.get("segment_started_at") or time.time())
                )
                max_tokens = int(budget.get("max_tokens") or self.cfg.agent_max_tokens_per_run)
                max_calls = int(budget.get("max_llm_calls") or self.cfg.agent_max_llm_calls_per_run)
                max_wall = float(budget.get("max_wall_seconds") or self.cfg.agent_max_wall_seconds)
                total_tokens = int(usage_snapshot.get("prompt_tokens") or 0) + int(
                    usage_snapshot.get("completion_tokens") or 0
                )
                calls = int(usage_snapshot.get("calls") or 0)
            if wall > max_wall or total_tokens > max_tokens or calls > max_calls:
                reason = (
                    f"已运行约 {int(wall)} 秒，超过上限 {int(max_wall)} 秒"
                    if wall > max_wall
                    else f"已消耗约 {total_tokens} tokens / {calls} 次调用，超过预算 {max_tokens} tokens / {max_calls} 次"
                )
                self._interrupt(
                    run_id,
                    kind="budget_exceeded",
                    title="已达到本次流程预算上限",
                    message=f"{reason}。流程已暂停，可继续追加预算或取消。",
                    payload={"wall_seconds": round(wall, 1), "tokens": total_tokens, "calls": calls},
                    options=[
                        {"action": "continue", "label": "追加预算并继续"},
                        {"action": "cancel", "label": "停止流程"},
                    ],
                    event_type="budget_paused",
                )
                return

            self._set_phase_label(run_id, phase)
            try:
                if phase == "preparing":
                    self._phase_preparing(run_id)
                elif phase == "planning":
                    self._phase_planning(run_id)
                elif phase == "writing":
                    self._phase_writing(run_id, usage)
                elif phase == "checking":
                    self._phase_checking(run_id)
                elif phase == "reviewing":
                    self._phase_reviewing(run_id, usage)
                elif phase == "fixing":
                    self._phase_fixing(run_id, usage)
                elif phase == "rechecking":
                    self._phase_rechecking(run_id, usage)
                elif phase == "routing":
                    self._phase_routing(run_id)
                elif phase == "finalizing":
                    self._phase_finalizing(run_id)
                else:
                    raise RuntimeError(f"未知阶段：{phase}")
            except OcrRequired as exc:
                self._interrupt(
                    run_id,
                    kind="ocr_required",
                    title="需要先处理扫描件 OCR",
                    message=str(exc),
                    payload=exc.payload,
                    options=[
                        {"action": "continue", "label": "已处理，继续"},
                        {"action": "cancel", "label": "取消流程"},
                    ],
                    event_type="interrupt_raised",
                )
                return
            except jobs.JobCancelled:
                raise
            except RuntimeError as exc:
                # 子 Agent 调用失败等可恢复错误：暂停等待用户重试/取消
                self._interrupt(
                    run_id,
                    kind="agent_error",
                    title="子任务调用失败，已暂停",
                    message=str(exc),
                    payload={"phase": phase},
                    options=[
                        {"action": "continue", "label": "重试当前阶段"},
                        {"action": "cancel", "label": "取消流程"},
                    ],
                    event_type="agent_error",
                )
                return

            with SessionLocal() as session:
                run = session.get(store.WorkflowRun, run_id)
                if run is None or run.status in TERMINAL_STATUSES:
                    return

    # ------------------------------------------------------------------ 工具
    def _set_phase_label(self, run_id: UUID, phase: str) -> None:
        pct_map = {
            "preparing": 8,
            "planning": 16,
            "writing": 25,
            "checking": 55,
            "reviewing": 62,
            "fixing": 76,
            "rechecking": 88,
            "routing": 90,
            "finalizing": 96,
        }
        self.report(pct_map.get(phase, 50), PHASE_LABELS.get(phase, "AI 流程运行中"))

    def _set_phase(self, run_id: UUID, phase: str, message: str | None = None) -> None:
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            old = run.phase
            run.phase = phase
            state = dict(run.state or {})
            state["current_phase"] = phase
            run.state = state
            if message:
                run.summary = message[:500]
                store.add_event(
                    session,
                    run.id,
                    "phase_changed",
                    message,
                    {"from": old, "to": phase},
                )
            store.sync_meta(session, run)

    def _set_summary(self, run_id: UUID, message: str) -> None:
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            run.summary = message[:500]
            store.sync_meta(session, run)

    def _mark_task_running(self, task_id: UUID | None) -> None:
        if task_id is None:
            return
        with SessionLocal() as session, session.begin():
            task = session.get(store.WorkflowTask, task_id)
            if task is not None and task.status == "pending":
                store.start_task(session, task, "开始生成")

    def _interrupt(
        self,
        run_id: UUID,
        *,
        kind: str,
        title: str,
        message: str,
        payload: dict[str, Any] | None = None,
        options: list[dict[str, str]] | None = None,
        event_type: str = "interrupt_raised",
    ) -> None:
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            existing = session.scalar(
                select(store.WorkflowInterrupt).where(
                    store.WorkflowInterrupt.run_id == run.id,
                    store.WorkflowInterrupt.status == "open",
                    store.WorkflowInterrupt.kind == kind,
                )
            )
            if existing is None:
                store.raise_interrupt(
                    session,
                    run,
                    kind=kind,
                    title=title,
                    message=message,
                    payload=payload or {},
                    options=options or [{"action": "continue", "label": "继续"}],
                )
            store.sync_meta(session, run)

    def _update_memory(
        self,
        run_id: UUID,
        phase_note: str,
        recent_action: str,
        *,
        failed_attempts: str | None = None,
        add_round: bool = False,
    ) -> None:
        try:
            with SessionLocal() as session, session.begin():
                run = session.get(store.WorkflowRun, run_id)
                if run is None:
                    return
                findings = list(session.scalars(select(AgentFinding).where(AgentFinding.run_id == run_id)))
                state = dict(run.state or {})
                decisions = state.get("decisions") or []
                text = context.compact_working_memory(
                    run,
                    findings,
                    phase_note,
                    recent_action,
                    decisions=decisions,
                    failed_attempts=failed_attempts,
                    max_tokens=int(self.cfg.agent_working_memory_max_tokens),
                )
                state["working_memory"] = text
                run.state = state
                if add_round:
                    store.add_memory(
                        session,
                        run_id,
                        "round_summary",
                        text[:600] or f"第 {run.iteration} 轮：{phase_note}",
                        iteration=run.iteration,
                        content={
                            "phase_note": phase_note,
                            "recent_action": recent_action,
                            "iteration": run.iteration,
                        },
                    )
                store.sync_meta(session, run)
        except Exception:  # noqa: BLE001
            log.debug("update memory failed", exc_info=True)

    def _load_common(self, tender_id: UUID) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], str, str]:
        extract = pipeline.read_artifact(tender_id, "extract") or {}
        outline = pipeline.read_artifact(tender_id, "outline") or {}
        parse = pipeline.read_artifact(tender_id, "parse") or {}
        with SessionLocal() as session:
            from app.services import bidder_profiles

            bidder = bidder_profiles.profile_for_tender(session, tender_id)
            bidder_text = context.bidder_block(bidder)
        return extract, outline, parse, bidder_text, ""

    def _run_decision_text(self, run_id: UUID) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            state = dict(run.state or {}) if run else {}
        decisions = list(state.get("decisions") or [])
        conflicts = list(state.get("clarify_conflicts") or [])
        return decisions, conflicts, context.decision_block(decisions, conflicts)

    # ------------------------------------------------------------------ preparing
    def _phase_preparing(self, run_id: UUID) -> None:
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            tender_id = run.tender_id
            mode = run.mode
            tender = session.get(Tender, tender_id)
            if tender is None:
                raise RuntimeError("项目不存在")
            pdf_path = tender_admin.pdf_path_for(tender, self.cfg)

        if not LLMClient(self.cfg).available:
            raise RuntimeError("LLM 未配置：请先在 .env 中配置 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")

        with SessionLocal() as session:
            existing_sections = list(
                session.scalars(select(Section).where(Section.tender_id == tender_id))
            )
        parsed = pipeline.read_artifact(tender_id, "parse")
        if mode == "improve" and (not parsed or not pipeline.read_artifact(tender_id, "extract") or not existing_sections):
            raise RuntimeError("当前项目还没有完整草稿，请先用全 AI 自动写标或 AI 辅助写标生成")

        # 1) 解析
        self.report(6, "读取招标文件与台账")
        if not parsed:
            if pdf_path is None or not pdf_path.is_file():
                raise RuntimeError("找不到上传的 PDF 文件")
            parsed_obj = parse_tender(pdf_path, self.cfg, with_tables=True, ocr_text=None)
            parsed_dict = parsed_obj.model_dump(mode="json")
            pipeline._save(tender_id, "parse", parsed_dict)
            with SessionLocal() as session, session.begin():
                repo.reset_pipeline(session, tender_id)
                repo.store_parse(session, tender_id, parsed_dict)
                tender = session.get(Tender, tender_id)
                if tender is not None:
                    tender.status = "parsed"
                    tender.page_count = len(parsed_dict.get("pages") or [])
            parsed = parsed_dict
            existing_sections = []

        if not pipeline.read_artifact(tender_id, "extract"):
            parsed_obj = ParsedTender.model_validate(parsed)
            ocr_text = ocr.load_cache(ocr.tender_cache_path(tender_id, self.cfg))
            warnings = [str(w) for w in (parsed.get("warnings") or [])]
            if any("scanned_unsupported" in w for w in warnings) and not ocr_text:
                raise OcrRequired(
                    "这份 PDF 疑似扫描件，缺少可用的文本层。请先到「读标要求」页运行 OCR，完成后再继续 AI 流程。",
                    {"tender_id": str(tender_id)},
                )
            self.report(10, "抽取关键事实、评分项与否决条款")
            llm = LLMClient(self.cfg)
            llm.stage = "workflow:extract"
            extract_obj = extract_all(parsed_obj, llm, self.cfg)
            extract_dict = extract_obj.model_dump(mode="json")
            pipeline._save(tender_id, "extract", extract_dict)
            with SessionLocal() as session, session.begin():
                repo.store_extraction(session, tender_id, extract_dict)
                tender = session.get(Tender, tender_id)
                if tender is not None:
                    tender.status = "extracted"

        # 2) 大纲
        if not pipeline.read_artifact(tender_id, "outline"):
            extract_json = pipeline.read_artifact(tender_id, "extract") or {}
            form_items = [
                FormItem(title=str(f.get("title") or ""), page=f.get("page"), requirement=str(f.get("requirement") or ""))
                for f in extract_json.get("formats") or []
                if isinstance(f, dict) and f.get("title")
            ]
            score_items = [
                ScoreItemBrief(
                    id=int(s.get("seq") or i + 1),
                    kind=str(s.get("kind") or "score"),
                    factor=str(s.get("factor") or ""),
                    standard=str(s.get("standard") or ""),
                    max_score=float(s["max_score"]) if s.get("max_score") is not None else None,
                    page=s.get("page"),
                )
                for i, s in enumerate(extract_json.get("scores") or [])
                if isinstance(s, dict) and s.get("factor")
            ]
            outline_obj = build_outline(form_items, score_items, facts=pipeline._facts(extract_json), cfg=self.cfg)
            outline_dict = json.loads(outline_obj.model_dump_json())
            pipeline._save(tender_id, "outline", outline_dict)
            with SessionLocal() as session, session.begin():
                tender = session.get(Tender, tender_id)
                if tender is not None:
                    tender.status = "outlined"
                store.add_event(
                    session,
                    run_id,
                    "outline_built",
                    f"生成大纲：{len(outline_dict.get('sections') or [])} 节",
                    {"sections": len(outline_dict.get("sections") or [])},
                )
        else:
            outline_dict = pipeline.read_artifact(tender_id, "outline") or {}

        # 2.5) 读标后的投标人资料补充清单：自动流程在前置阶段暂停确认
        need_gate = False
        checklist: dict[str, Any] = {}
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            state_now = dict(run.state or {})
            if not state_now.get("bidder_checklist_ack"):
                checklist = bidder_checklist.build_checklist(session, tender_id)
                need_gate = bidder_checklist.needs_ack(checklist, state_now)
                if need_gate and bidder_checklist.auto_ack_in_full_auto(
                    checklist,
                    state_now,
                    run.mode,
                    getattr(self.cfg, "agent_full_auto_defer_residual", True),
                ):
                    # 全自动模式无人值守：按现有资料继续写作，缺口留待人工复核，不允许编造
                    state_now["bidder_checklist_ack"] = True
                    state_now["bidder_checklist_auto_ack"] = True
                    run.state = state_now
                    store.add_event(
                        session,
                        run_id,
                        "bidder_checklist_auto_ack",
                        f"全自动模式：{checklist.get('summary') or '投标人资料存在缺口'}，按现有资料继续（不编造）",
                        {"blocking": [str(i.get("label") or "") for i in checklist.get("blocking") or []]},
                        level="warn",
                    )
                    session.commit()
                    need_gate = False
        if need_gate:
            blocking = checklist.get("blocking") or []
            labels = [str(i.get("label") or "") for i in blocking[:8]]
            self._interrupt(
                run_id,
                kind="bidder_checklist",
                title="投标人资料需要补充确认",
                message=(
                    f"{checklist.get('summary') or '资料存在缺口'}。建议先到「投标人资料」补充后再继续写作；"
                    f"选择继续将严格按现有资料撰写，缺失项留待填写，不允许编造。\n"
                    f"需确认项：{'、'.join(labels)}"
                ),
                payload={"checklist": checklist},
                options=[
                    {"action": "continue", "label": "按现有资料继续（不编造）"},
                    {"action": "cancel", "label": "先暂停，去补充资料"},
                ],
            )
            return

        # 3) 澄清冲突入上下文
        conflicts: list[dict[str, Any]] = []
        try:
            with SessionLocal() as session:
                consistency = clarify.build_consistency(session, tender_id)
            conflicts = [
                item
                for item in consistency.get("items") or []
                if item.get("state") == "conflict"
            ]
        except Exception:  # noqa: BLE001
            log.debug("clarify consistency skipped", exc_info=True)

        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            state = dict(run.state or {})
            state["clarify_conflicts"] = conflicts[:6]
            state.setdefault("decisions", [])
            state.setdefault("changed_seqs", [])
            state.setdefault("write_seqs", [s.get("seq") for s in outline_dict.get("sections") or [] if s.get("seq")])
            state.setdefault("allow_placeholders", False)
            state.setdefault("allow_rule_blockers", False)
            state["no_progress_rounds"] = 0
            run.state = state
            if conflicts:
                store.add_event(
                    session,
                    run.id,
                    "clarify_notice",
                    f"发现 {len(conflicts)} 项澄清/答疑冲突，写作时将提示模型注意口径",
                    {"count": len(conflicts), "labels": [c.get("label") for c in conflicts]},
                    level="warn",
                )
            store.sync_meta(session, run)
            if mode == "improve":
                # 保留正文，直接进入检查 → 审查 → 修复
                store.add_event(session, run.id, "phase_changed", "已有成稿：保留正文，直接进入检查与审查", {"to": "checking"})

        self._update_memory(
            run_id,
            "台账与大纲已准备好",
            "读取项目资料，确认澄清冲突，进入检查/写作准备",
            add_round=True,
        )
        if mode == "improve":
            self._set_phase(run_id, "checking")
        else:
            self._plan_phase = True
            self._set_phase(run_id, "planning")

    # ------------------------------------------------------------------ planning
    def _phase_planning(self, run_id: UUID) -> None:
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            tender_id = run.tender_id
        outline = pipeline.read_artifact(tender_id, "outline") or {}
        sections = [s for s in outline.get("sections") or [] if isinstance(s, dict) and s.get("seq")]
        write_seqs = [int(s["seq"]) for s in sections]
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            state = dict(run.state or {})
            state["write_seqs"] = write_seqs
            run.state = state
            llm_count = sum(1 for s in sections if (s.get("strategy") or "") == "llm")
            store.add_event(
                session,
                run.id,
                "writing_planned",
                f"规划写作：共 {len(write_seqs)} 章，其中模型写作 {llm_count} 章，模板/照录章节按规则生成",
                {"total": len(write_seqs), "llm": llm_count},
            )
            store.sync_meta(session, run)
        self._set_phase(run_id, "writing", "开始章节写作")
        self._update_memory(run_id, "写作计划已生成", f"计划写作 {len(write_seqs)} 章（模型章 {llm_count} 章）", add_round=True)

    # ------------------------------------------------------------------ writing
    def _phase_writing(self, run_id: UUID, usage: store.RunUsage) -> None:
        started = time.perf_counter()
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            tender_id = run.tender_id
            state = dict(run.state or {})
            write_seqs = set(int(s) for s in (state.get("write_seqs") or []))
        extract = pipeline.read_artifact(tender_id, "extract") or {}
        outline = pipeline.read_artifact(tender_id, "outline") or {}
        parse = pipeline.read_artifact(tender_id, "parse") or {}
        sections = [
            dict(s)
            for s in outline.get("sections") or []
            if isinstance(s, dict) and s.get("seq") and int(s["seq"]) in write_seqs
        ]
        if not sections:
            raise RuntimeError("大纲为空，无法写作")
        _, _, decision_text = self._run_decision_text(run_id)
        _, _, _, bidder_text, _ = self._load_common(tender_id)
        with SessionLocal() as session:
            existing_rows = {
                row.seq: row
                for row in session.scalars(select(Section).where(Section.tender_id == tender_id))
            }
        rows_exist = bool(existing_rows)
        neighbor_rows = list(existing_rows.values())
        self.report(22, "准备章节素材")
        materials: dict[int, tuple[str, list[dict[str, Any]]]] = {}
        with SessionLocal() as session:
            for sec in sections:
                seq = int(sec["seq"])
                if (sec.get("strategy") or "") != "llm":
                    continue
                factors = [str(s.get("factor") or "") for s in context.score_items(extract, outline, seq)]
                query = knowledge.build_query(str(sec.get("title") or ""), factors, str(sec.get("title") or ""))
                try:
                    block, citations = knowledge.search_for_generation(
                        session, query, top_k=int(self.cfg.agent_knowledge_top_k), cfg=self.cfg
                    )
                except Exception:  # noqa: BLE001
                    block, citations = "", []
                if len(block) > int(self.cfg.agent_context_budget_tokens * 0.45) * 2:
                    block = block[: int(self.cfg.agent_context_budget_tokens * 0.45) * 2]
                citations_list = [
                    c.model_dump(mode="json") if hasattr(c, "model_dump") else dict(c)
                    for c in citations or []
                ]
                materials[seq] = (block or "", citations_list)

        # 准备任务行
        task_ids: dict[int, UUID] = {}
        to_generate: list[dict[str, Any]] = []
        preserved: list[dict[str, Any]] = []
        preserved_seqs: set[int] = set()
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            for sec in sections:
                seq = int(sec["seq"])
                key = f"write:{seq}"
                task, created = store.ensure_task(
                    session,
                    run_id,
                    task_key=key,
                    task_type="write_section",
                    section_id=existing_rows.get(seq).id if existing_rows.get(seq) else None,
                    section_seq=seq,
                    iteration=run.iteration,
                )
                if not created and task.status == "done":
                    preserved_seqs.add(seq)
                    continue
                existing = existing_rows.get(seq)
                strategy = sec.get("strategy") or "llm"
                if strategy != "llm" and existing is not None and (existing.body or "").strip():
                    store.start_task(session, task)
                    store.finish_task(
                        session,
                        task,
                        status="done",
                        summary=f"保留已有{outline_strategy_label(strategy)}内容（{len(existing.body or '')} 字，不重写）",
                        result={"preserved": True, "strategy": strategy},
                    )
                    preserved.append(sec)
                    preserved_seqs.add(seq)
                    store.add_event(
                        session,
                        run.id,
                        "section_preserved",
                        f"第 {seq} 章《{sec.get('title')}》为{outline_strategy_label(strategy)}，保留已有内容",
                        {"seq": seq, "strategy": strategy},
                    )
                    continue
                task_ids[seq] = task.id
                to_generate.append(sec)

        # 并行调用模型写作（llm 章节），非 llm 章节在主线程直接生成
        drafts: dict[int, Any] = {}
        errors: dict[int, str] = {}
        llm_sections = [
            sec for sec in to_generate if (sec.get("strategy") or "llm") == "llm"
        ]
        simple_sections = [sec for sec in to_generate if (sec.get("strategy") or "llm") != "llm"]

        def _write(sec: dict[str, Any], *, llm: LLMClient | None, force_degraded: bool = False) -> Any:
            seq = int(sec["seq"])
            material_block, citations = materials.get(seq, ("", []))
            return write.write_section(
                sec,
                extract=extract,
                outline=outline,
                parse=parse,
                llm=llm,
                cfg=self.cfg,
                neighbor_rows=neighbor_rows,
                bidder_text=bidder_text,
                decision_text=decision_text,
                material_block=material_block,
                citations=citations,
                neighbor_text=context.neighbor_block(neighbor_rows, seq),
                force_degraded=force_degraded,
            )

        def _generate_one(sec: dict[str, Any]) -> Any:
            self._mark_task_running(task_ids.get(int(sec["seq"])))
            llm = LLMClient(self.cfg, on_usage=usage)
            llm.stage = "workflow:write"
            return _write(sec, llm=llm)

        def _block_dicts(d: Any) -> list[Any]:
            return [
                b.model_dump(mode="json") if hasattr(b, "model_dump") else b
                for b in d.blocks
            ]

        if llm_sections:
            workers = max(1, min(int(self.cfg.agent_write_concurrency), len(llm_sections)))
            self._set_summary(
                run_id,
                f"章节写作中：共 {len(to_generate)} 章（模型 {len(llm_sections)} 章，并发 {workers}）",
            )
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = {pool.submit(_generate_one, sec): sec for sec in llm_sections}
                done_count = 0
                for fut in as_completed(futures):
                    sec = futures[fut]
                    seq = int(sec["seq"])
                    done_count += 1
                    self.report(25 + 22 * done_count / max(1, len(llm_sections)), f"正在写作第 {seq} 章")
                    self._set_summary(
                        run_id,
                        f"章节写作中：模型章已完成 {done_count}/{len(llm_sections)}（最近第 {seq} 章）",
                    )
                    try:
                        drafts[seq] = fut.result()
                    except Exception as exc:  # noqa: BLE001
                        log.warning("section %s write failed: %s", seq, exc)
                        errors[seq] = str(exc)

        for sec in simple_sections:
            seq = int(sec["seq"])
            try:
                drafts[seq] = _generate_one(sec)
            except Exception as exc:  # noqa: BLE001
                log.warning("section %s write failed: %s", seq, exc)
                errors[seq] = str(exc)

        # 失败章节降级为结构草稿（不编造正文），保证流程继续并提示补写
        for sec in to_generate:
            seq = int(sec["seq"])
            if seq in drafts:
                continue
            is_llm = (sec.get("strategy") or "llm") == "llm"
            llm = LLMClient(self.cfg) if is_llm else None
            try:
                draft = _write(sec, llm=llm, force_degraded=True)
                if errors.get(seq):
                    draft.warnings = [*draft.warnings, f"模型写作失败，已生成结构草稿：{errors[seq][:120]}"]
                drafts[seq] = draft
            except Exception as exc:  # noqa: BLE001
                log.warning("section %s degraded fallback failed: %s", seq, exc)
                # 最后兜底：最小占位草稿
                drafts[seq] = write.make_degraded_draft(sec, f"写作失败：{errors.get(seq) or exc}")

        # 大纲里没有任何“承诺/响应类”章节时，把兜底承诺补到本轮写出的第一章模型正文
        llm_outline = [s for s in sections if (s.get("strategy") or "llm") == "llm"]
        has_carrier = any(
            is_commitment_carrier(
                str(s.get("title") or ""),
                [context.section_score_block(extract, outline, int(s["seq"]))],
            )
            for s in llm_outline
        )
        if llm_outline and not has_carrier:
            facts = extract_fact_values(extract)
            for sec in llm_outline:
                d = drafts.get(int(sec["seq"]))
                if d is None or getattr(d, "status", "") in ("degraded", "failed"):
                    continue
                body, patched = ensure_commitment_clauses(d.body, facts)
                if patched:
                    d.body = body
                    d.blocks = split_paragraphs(body)
                    d.word_count = len(body)
                    d.warnings.append(FALLBACK_WARNING)
                break

        # 落库
        preserved_blocks: dict[int, Any] = {}
        for seq, row in existing_rows.items():
            if seq not in {int(s["seq"]) for s in sections}:
                preserved_blocks[seq] = row

        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            if not rows_exist:
                gen_sections = []
                for sec in sections:
                    seq = int(sec["seq"])
                    d = drafts[seq]
                    citations = materials.get(seq, ("", []))[1]
                    gen_sections.append(
                        {
                            "id": str(sec.get("id") or f"sec-{seq}"),
                            "seq": seq,
                            "title": sec.get("title") or d.title,
                            "strategy": d.strategy,
                            "target_words": int(sec.get("target_words") or 600),
                            "source_tag": getattr(d, "source_tag", None),
                            "body": d.body,
                            "word_count": d.word_count,
                            "blocking_issues": list(d.warnings),
                            "blocks": _block_dicts(d),
                            "citations": d.citations or citations,
                        }
                    )
                gen_payload = {"sections": gen_sections}
                pipeline._save(tender_id, "gen", gen_payload)
                repo.store_generation(session, tender_id, gen_payload)
                session.flush()
                rows_by_seq = {
                    row.seq: row
                    for row in session.scalars(select(Section).where(Section.tender_id == tender_id))
                }
            else:
                for sec in sections:
                    seq = int(sec["seq"])
                    if seq in preserved_seqs:
                        continue
                    d = drafts[seq]
                    row = existing_rows.get(seq)
                    if row is None:
                        outline_meta = {int(s["seq"]): s for s in sections}
                        meta = outline_meta.get(seq, {})
                        row = Section(
                            tender_id=tender_id,
                            seq=seq,
                            title=meta.get("title") or d.title,
                            strategy=d.strategy,
                            target_words=int(meta.get("target_words") or 600),
                            body=d.body,
                            blocks=_block_dicts(d),
                            word_count=d.word_count,
                            version=1,
                            citations=d.citations or materials.get(seq, ("", []))[1],
                            blocking_issues=list(d.warnings),
                            source_tag=getattr(d, "source_tag", None),
                        )
                        session.add(row)
                    else:
                        pipeline._snapshot(session, row, "agent_write")
                        row.body = d.body
                        row.blocks = _block_dicts(d)
                        row.word_count = d.word_count
                        row.title = sec.get("title") or row.title
                        row.citations = d.citations or materials.get(seq, ("", []))[1]
                        row.blocking_issues = list(d.warnings)
                        if getattr(d, "source_tag", None):
                            row.source_tag = d.source_tag
                        row.version += 1
                session.flush()
                gen_payload = pipeline._gen_from_session(session, tender_id)
                pipeline._save(tender_id, "gen", gen_payload)
                rows_by_seq = {
                    row.seq: row
                    for row in session.scalars(select(Section).where(Section.tender_id == tender_id))
                }

            # 更新任务
            for sec in sections:
                seq = int(sec["seq"])
                row = rows_by_seq.get(seq)
                if row is None or seq not in task_ids:
                    continue
                task = session.get(store.WorkflowTask, task_ids[seq])
                if task is None:
                    continue
                if task.status != "done":
                    d = drafts[seq]
                    summary = f"第 {seq} 章写作完成（{d.word_count} 字）"
                    if d.warnings:
                        summary += f"；注意：{d.warnings[0][:80]}"
                    store.finish_task(
                        session,
                        task,
                        status="done",
                        summary=summary,
                        result={
                            "word_count": d.word_count,
                            "status": d.status,
                            "warnings": list(d.warnings),
                            "citations": len(d.citations or materials.get(seq, ("", []))[1]),
                        },
                    )
                    store.add_event(
                        session,
                        run.id,
                        "section_written",
                        f"第 {seq} 章《{row.title}》完成：{d.word_count} 字（{outline_strategy_label(row.strategy)}）",
                        {"seq": seq, "word_count": d.word_count, "status": d.status, "warnings": list(d.warnings)},
                        level="warn" if d.warnings else "info",
                    )
                if task.section_id is None:
                    task.section_id = row.id

            tender = session.get(Tender, tender_id)
            if tender is not None:
                tender.status = "generated"
            total_words = sum(int(d.word_count or 0) for d in drafts.values())
            store.add_event(
                session,
                run.id,
                "writing_finished",
                f"章节写作完成：新写/重写 {len(drafts)} 章，保留 {len(preserved)} 章，约 {total_words} 字，用时 {time.perf_counter() - started:.1f}s",
                {"written": len(drafts), "preserved": len(preserved), "words": total_words},
            )
            store.sync_meta(session, run)
        self._update_memory(
            run_id,
            f"写作完成：新写/重写 {len(drafts)} 章，保留 {len(preserved)} 章",
            "所有章节成稿已落库，开始规则检查",
            add_round=True,
        )
        self._set_phase(run_id, "checking", "写作完成，进入规则检查")

    # ------------------------------------------------------------------ checking
    def _phase_checking(self, run_id: UUID) -> None:
        self.report(55, "提取技术参数并生成对照表")
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            tender_id = run.tender_id
        tech_note = ""
        try:
            tech_res = pipeline.auto_generate_tech_params(
                tender_id, self.cfg, report=self.report, refresh=False
            )
            if tech_res.get("skipped"):
                tech_note = "已有技术参数对照，跳过自动提取"
            elif tech_res.get("items"):
                sec = tech_res.get("section") or {}
                where = f"并写入《{sec['title']}》" if sec.get("replaced") else "（未找到偏离表章节，仅保存对照表）"
                tech_note = f"自动提取 {len(tech_res['items'])} 条技术参数{where}"
            elif tech_res.get("warnings"):
                tech_note = f"未提取到技术参数：{tech_res['warnings'][0]}"
        except Exception as exc:  # noqa: BLE001 - 自动提取失败不阻断后续规则检查
            log.warning("auto tech params failed: %s", exc)
            tech_note = f"技术参数自动提取失败：{exc}"

        choice_note = ""
        try:
            choice_res = pipeline.apply_profile_choices(tender_id, refresh=False)
            if choice_res.get("replaced"):
                choice_note = f"按投标人资料处理条件声明函 {choice_res['replaced']} 处（{choice_res['sections']} 章）"
        except Exception as exc:  # noqa: BLE001 - 声明函处理失败不阻断规则检查
            log.warning("auto declaration choices failed: %s", exc)
            choice_note = f"条件声明函自动处理失败：{exc}"

        self.report(56, "运行规则检查与合规校验")
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            if tech_note:
                store.add_event(
                    session,
                    run.id,
                    "tech_params_auto",
                    tech_note,
                    {"note": tech_note},
                    level="warn" if "失败" in tech_note or "未提取" in tech_note else "info",
                )
            if choice_note:
                store.add_event(
                    session,
                    run.id,
                    "declaration_choices_auto",
                    choice_note,
                    {"note": choice_note},
                    level="warn" if "失败" in choice_note else "info",
                )
            extract = pipeline.read_artifact(tender_id, "extract") or {}
            outline = pipeline.read_artifact(tender_id, "outline") or {}
            gen = pipeline._gen_from_session(session, tender_id)
            pipeline._save(tender_id, "gen", gen)
            report = pipeline._refresh_checks(
                session,
                tender_id,
                extract,
                outline,
                gen,
                content_changed=False,
                mark_ai_review_stale=False,
            )
            tender = session.get(Tender, tender_id)
            if tender is not None:
                tender.status = "ready"
            stats = getattr(report, "stats", {}) or {}
            must_fix = int(stats.get("must_fix", 0) if isinstance(stats, dict) else 0)
            unverifiable = int(stats.get("unverifiable", 0) if isinstance(stats, dict) else 0)
            rule_sync = rule_findings.sync_rule_findings(
                session,
                run.id,
                tender_id,
                iteration=int(run.iteration or 0),
                max_attempts=int(self.cfg.agent_max_fix_attempts_per_finding),
            )
            store.add_event(
                session,
                run.id,
                "checks_finished",
                f"规则检查完成：必须修 {must_fix} 项，无法核验 {unverifiable} 项（可自动修复 {rule_sync['auto_fixable']} 项，需补资料/人工 {rule_sync['manual']} 项）",
                {
                    "must_fix": must_fix,
                    "unverifiable": unverifiable,
                    "can_export": bool(getattr(report, "can_export", False)),
                    "rule_sync": rule_sync,
                },
                level="warn" if must_fix else "info",
            )
            store.sync_meta(session, run)
        self._update_memory(
            run_id,
            f"规则检查完成：必须修 {must_fix} 项，无法核验 {unverifiable} 项",
            "规则检查结束，交给独立审查子 Agent",
            add_round=True,
        )
        self._set_phase(run_id, "reviewing", "规则检查完成，进入独立审查")

    # ------------------------------------------------------------------ reviewing
    def _phase_reviewing(self, run_id: UUID, usage: store.RunUsage) -> None:
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            tender_id = run.tender_id
            iteration = int(run.iteration or 0)
        decisions, conflicts, decision_text = self._run_decision_text(run_id)
        _, _, _, bidder_text, _ = self._load_common(tender_id)
        self.report(63, "独立审查子 Agent 审阅成稿")
        try:
            result = review.review_sections(
                tender_id=tender_id,
                run_id=run_id,
                cfg=self.cfg,
                usage=usage,
                bidder_text=bidder_text,
                decisions=decisions,
                conflicts=conflicts,
                seqs=None,
                iteration=iteration,
                max_attempts=int(self.cfg.agent_max_fix_attempts_per_finding),
            )
        except RuntimeError:
            raise
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            counts = store.finding_counts(session, run_id)
            store.add_event(
                session,
                run.id,
                "review_finished",
                f"独立审查完成：审查 {len(result.get('reviewed_seqs') or [])} 章，发现/确认 {result.get('findings_seen', 0)} 条问题（高风险 {counts['high_open']}，中风险 {counts['medium_open']}，待人工 {counts['needs_user']}，低风险不改 {counts['wont_fix']}）",
                {"iteration": iteration, "stats": result, "counts": counts},
            )
            store.sync_meta(session, run)
        self._update_memory(
            run_id,
            f"第 {iteration} 轮独立审查：发现/确认 {result.get('findings_seen', 0)} 条，待人工 {counts['needs_user']} 条",
            "审查结果已写入 finding 台账，准备自动修复",
            add_round=True,
        )
        self._route_after_review(run_id)

    def _route_after_review(self, run_id: UUID) -> None:
        """把调度权交给主 Agent：进入 routing 阶段，由 orchestrator 根据台账事实选择下一步。"""
        self._set_phase(run_id, "routing", None)

    def _phase_routing(self, run_id: UUID) -> None:
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            decision = orchestrator.decide_next_action(session, run, self.cfg)
            orchestrator.log_decision(session, run, decision)
            state = dict(run.state or {})
            if decision.action == "extend_rounds":
                run.max_iterations = int(decision.payload.get("new_limit") or run.max_iterations or 1)
                state["round_changed"] = False
                state["no_progress_rounds"] = 0
                state["before_fix_fps"] = sorted(
                    f.fingerprint
                    for f in session.scalars(
                        select(AgentFinding).where(
                            AgentFinding.run_id == run.id,
                            AgentFinding.status.in_(("open", "fixing")),
                            AgentFinding.auto_fixable.is_(True),
                        )
                    )
                )
                state["fix_round_seqs"] = []
                run.phase = "fixing"
                state["current_phase"] = "fixing"
                run.state = state
                store.add_event(
                    session,
                    run.id,
                    "rounds_extended",
                    f"主 Agent 自动追加轮次：上限提高到 {run.max_iterations}（有实际修复进展）",
                    {"iteration": run.iteration, "max_iterations": run.max_iterations, **decision.payload},
                )
                store.sync_meta(session, run)
                return
            if decision.action == "fix" and decision.phase:
                state["round_changed"] = False
                state["before_fix_fps"] = sorted(
                    f.fingerprint
                    for f in session.scalars(
                        select(AgentFinding).where(
                            AgentFinding.run_id == run.id,
                            AgentFinding.status.in_(("open", "fixing")),
                            AgentFinding.auto_fixable.is_(True),
                        )
                    )
                )
                state["fix_round_seqs"] = []
                run.phase = decision.phase
                state["current_phase"] = decision.phase
                run.state = state
                store.add_event(
                    session,
                    run.id,
                    "phase_changed",
                    f"第 {run.iteration} 轮：{decision.reason}",
                    {"to": decision.phase, "decision": decision.action, "payload": decision.payload},
                )
                store.sync_meta(session, run)
                return
            if decision.action == "finalize" and decision.phase:
                if run.mode == "full" and decision.payload.get("auto_defer"):
                    residual = list(
                        session.scalars(
                            select(AgentFinding).where(
                                AgentFinding.run_id == run.id,
                                AgentFinding.status.in_(("open", "fixing", "needs_user")),
                            )
                        )
                    )
                    for f in residual:
                        f.status = "accepted"
                        f.requires_user_input = False
                        store.add_memory(
                            session,
                            run.id,
                            "decision_note",
                            f"全自动模式暂保留待人工复核：第 {f.section_seq} 章 [{f.severity}] {f.issue[:120]}",
                            section_id=f.section_id,
                            finding_id=f.id,
                            iteration=run.iteration,
                        )
                    if residual:
                        state["auto_deferred_count"] = len(residual)
                        state["auto_deferred_ids"] = [str(f.id) for f in residual]
                        store.add_event(
                            session,
                            run.id,
                            "auto_deferred",
                            f"全自动模式：{len(residual)} 条未自动修复的问题已记录为待人工复核，不阻塞定稿",
                            {
                                "count": len(residual),
                                "items": [
                                    {
                                        "section_seq": f.section_seq,
                                        "severity": f.severity,
                                        "issue": f.issue[:160],
                                    }
                                    for f in residual[:15]
                                ],
                            },
                            level="warn",
                        )
                    review.sync_ai_review(session, run.id, run.tender_id)
                run.phase = decision.phase
                state["current_phase"] = decision.phase
                run.state = state
                store.add_event(
                    session,
                    run.id,
                    "phase_changed",
                    decision.reason,
                    {"to": decision.phase, "decision": decision.action, "payload": decision.payload},
                )
                store.sync_meta(session, run)
                return
            if decision.action == "pause_no_progress":
                store.raise_interrupt(
                    session,
                    run,
                    kind="no_progress",
                    title="连续多轮修复没有明显进展",
                    message=f"已连续 {decision.payload.get('no_progress_rounds', 0)} 轮没有消除同一批问题，继续重试大概率无效，建议人工看一下或接受现状。",
                    payload=decision.payload,
                    options=[
                        {"action": "continue", "label": "忽略未修问题并继续"},
                        {"action": "cancel", "label": "停止并保留当前稿"},
                    ],
                )
                store.sync_meta(session, run)
                return
            if decision.action == "pause_max_iterations":
                store.raise_interrupt(
                    session,
                    run,
                    kind="max_iterations",
                    title="已达到最大自动修复轮次",
                    message=f"{decision.reason}。可追加轮次继续，或转人工处理。",
                    payload=decision.payload,
                    options=[
                        {"action": "continue", "label": "再跑几轮"},
                        {"action": "cancel", "label": "停止并保留当前稿"},
                    ],
                )
                store.sync_meta(session, run)
                return
            # ask_user：把待人工问题交给用户确认
            needs_user = list(
                session.scalars(
                    select(AgentFinding).where(
                        AgentFinding.run_id == run.id,
                        AgentFinding.status == "needs_user",
                        AgentFinding.severity.in_(("high", "medium")),
                    )
                )
            )
            store.raise_interrupt(
                session,
                run,
                kind="finding_needs_user",
                title="有需要你确认或人工处理的问题",
                message=f"共有 {len(needs_user)} 条中/高风险问题不适合自动修改（含规则问题与审查建议），请逐条「接受不改」或按建议补资料/手动修改后再继续。",
                payload={
                    "findings": [
                        {
                            "id": str(f.id),
                            "section_seq": f.section_seq,
                            "severity": f.severity,
                            "category": f.category,
                            "issue": f.issue,
                            "suggestion": f.suggestion,
                        }
                        for f in needs_user
                    ]
                },
                options=[
                    {"action": "continue", "label": "已处理，重新审查并继续"},
                    {"action": "cancel", "label": "停止并保留当前稿"},
                ],
            )
            store.sync_meta(session, run)

    # ------------------------------------------------------------------ fixing
    def _phase_fixing(self, run_id: UUID, usage: store.RunUsage) -> None:
        started = time.perf_counter()
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            tender_id = run.tender_id
            iteration = int(run.iteration or 0)
            findings = list(
                session.scalars(
                    select(AgentFinding)
                    .where(
                        AgentFinding.run_id == run_id,
                        AgentFinding.status.in_(("open", "fixing")),
                    )
                    .order_by(AgentFinding.section_seq, AgentFinding.created_at)
                )
            )
            section_fix_counts = dict((run.state or {}).get("section_fix_counts") or {})
        max_attempts = int(self.cfg.agent_max_fix_attempts_per_finding)
        eligible = [
            f for f in findings if f.auto_fixable and f.attempts < min(f.max_attempts, max_attempts)
        ]
        frozen_seqs = orchestrator.frozen_section_seqs(
            {"section_fix_counts": section_fix_counts}, self.cfg
        )
        frozen_items = [f for f in eligible if int(f.section_seq or 0) in frozen_seqs]
        if frozen_items:
            with SessionLocal() as session, session.begin():
                run_row = session.get(store.WorkflowRun, run_id)
                for finding in session.scalars(
                    select(AgentFinding).where(AgentFinding.id.in_([f.id for f in frozen_items]))
                ).all():
                    finding.status = "needs_user"
                    finding.requires_user_input = True
                    finding.attempts = max(
                        int(finding.attempts or 0) + 1, int(finding.max_attempts or 1)
                    )
                if run_row is not None:
                    store.add_event(
                        session,
                        run_id,
                        "fix_section_frozen",
                        f"第 {'、'.join(str(x) for x in sorted({int(f.section_seq or 0) for f in frozen_items}))} "
                        f"章已连续修复达到上限，暂停继续改动并转为待人工复核（避免删了又加的振荡）",
                        {
                            "section_seqs": sorted({int(f.section_seq or 0) for f in frozen_items}),
                            "finding_ids": [str(f.id) for f in frozen_items],
                        },
                        level="warn",
                    )
                    store.sync_meta(session, run_row)
            eligible = [f for f in eligible if int(f.section_seq or 0) not in frozen_seqs]
        # 同一章节每轮最多取 3 条（规则问题与独立审查建议一起排队，避免互相挤占）
        groups: dict[int, list[AgentFinding]] = {}
        for f in eligible:
            bucket = groups.setdefault(f.section_id, [])
            if len(bucket) < 3:
                bucket.append(f)
        if not groups:
            self._route_after_review(run_id)
            return
        extract, outline, parse, bidder_text, _ = self._load_common(tender_id)
        decisions, conflicts, decision_text = self._run_decision_text(run_id)
        applied_any = False
        applied_seqs: list[int] = []
        failed_notes: list[str] = []

        for idx, (section_id, items) in enumerate(groups.items(), start=1):
            self.report(76 + 8 * idx / max(1, len(groups)), f"修复子 Agent 处理第 {items[0].section_seq} 章")
            group_attempt = max(int(f.attempts or 0) for f in items) + 1
            task_key = f"fix:{iteration}:{section_id}:{group_attempt}"
            with SessionLocal() as session, session.begin():
                run = session.get(store.WorkflowRun, run_id)
                if run is None:
                    return
                task, created = store.ensure_task(
                    session,
                    run_id,
                    task_key=task_key,
                    task_type="fix",
                    section_id=section_id,
                    section_seq=int(items[0].section_seq),
                    iteration=iteration,
                )
                if not created and task.status == "done":
                    continue
                store.start_task(session, task)
                task_id = task.id
            try:
                result = fix.fix_findings_group(
                    tender_id=tender_id,
                    run_id=run_id,
                    cfg=self.cfg,
                    usage=usage,
                    section_id=section_id,
                    finding_ids=[f.id for f in items],
                    task_id=task_id,
                    extract=extract,
                    outline=outline,
                    bidder_text=bidder_text,
                    decision_text=decision_text,
                )
            except Exception as exc:  # noqa: BLE001
                log.exception("fix group failed")
                full_auto = False
                with SessionLocal() as session, session.begin():
                    run_row = session.get(store.WorkflowRun, run_id)
                    full_auto = bool(
                        run_row is not None
                        and run_row.mode == "full"
                        and getattr(self.cfg, "agent_full_auto_defer_residual", True)
                    )
                    task = session.get(store.WorkflowTask, task_id)
                    if task is not None:
                        store.finish_task(session, task, status="failed", summary="修复调用失败", error=str(exc))
                    if full_auto:
                        # 全自动模式：单个修复子任务失败（如模型输出截断）不中断整条流程，
                        # 本组问题标记为待人工复核并继续处理其他章节。
                        for finding in session.scalars(
                            select(AgentFinding).where(AgentFinding.id.in_([f.id for f in items]))
                        ).all():
                            finding.attempts = max(int(finding.attempts or 0) + 1, int(finding.max_attempts or 1))
                            finding.status = "needs_user"
                            finding.requires_user_input = True
                        store.add_event(
                            session,
                            run_id,
                            "fix_subagent_failed",
                            f"第 {int(items[0].section_seq)} 章修复子 Agent 调用失败，已转待人工复核并继续：{str(exc)[:120]}",
                            {"section_seq": int(items[0].section_seq), "finding_ids": [str(f.id) for f in items]},
                            level="warn",
                        )
                if full_auto:
                    continue
                raise RuntimeError(f"修复子 Agent 调用失败：{exc}") from exc

            status = result.get("status")
            with SessionLocal() as session, session.begin():
                run = session.get(store.WorkflowRun, run_id)
                if run is None:
                    return
                task = session.get(store.WorkflowTask, task_id)
                if task is not None and task.status != "done":
                    if status == "applied":
                        store.finish_task(
                            session,
                            task,
                            status="done",
                            summary=f"已应用自动修复：{result.get('summary') or '完成'}",
                            result={
                                "status": status,
                                "action": result.get("action"),
                                "finding_ids": [str(f.id) for f in items],
                                "patches": len(result.get("patches") or []),
                            },
                        )
                    else:
                        summary_text = {
                            "rejected": f"未应用（校验未通过）：{result.get('reason') or result.get('summary') or ''}",
                            "cannot_fix": f"转人工：{result.get('summary') or '模型判断无法自动修复'}",
                            "stale": f"未应用：{result.get('reason') or '章节版本已变化'}",
                            "policy_blocked": f"策略禁止自动修改：{result.get('reason') or ''}",
                        }.get(str(status), f"未应用：{result.get('reason') or result.get('summary') or status}")
                        store.finish_task(
                            session,
                            task,
                            status="done" if status != "stale" else "failed",
                            summary=summary_text,
                            error=result.get("reason") if status in ("rejected", "stale") else None,
                            result={"status": status, "finding_ids": [str(f.id) for f in items]},
                        )
                if status == "applied":
                    applied_any = True
                    seq = int(result.get("section_seq") or items[0].section_seq)
                    applied_seqs.append(seq)
                    state = dict(run.state or {})
                    changed = list(state.get("changed_seqs") or [])
                    if seq not in changed:
                        changed.append(seq)
                    state["changed_seqs"] = changed
                    fix_counts = dict(state.get("section_fix_counts") or {})
                    fix_counts[str(seq)] = int(fix_counts.get(str(seq), 0)) + 1
                    state["section_fix_counts"] = fix_counts
                    run.state = state
                    store.add_event(
                        session,
                        run.id,
                        "fix_applied",
                        f"第 {seq} 章自动修复已应用：{result.get('summary') or '完成'}"
                        + (
                            "（核对工具：" + "、".join(str(x.get("name") or "") for x in (result.get("tool_trace") or [])) + "）"
                            if result.get("tool_trace")
                            else ""
                        ),
                        {
                            "seq": seq,
                            "section_id": section_id,
                            "task_id": str(task_id),
                            "finding_ids": [str(f.id) for f in items],
                            "before_version": result.get("before_version"),
                            "after_version": result.get("after_version"),
                            "patches": result.get("patches"),
                            "tool_trace": result.get("tool_trace") or [],
                        },
                    )
                    store.add_memory(
                        session,
                        run_id,
                        "attempt_note",
                        f"第 {seq} 章修复[{status}]：{result.get('summary') or ''}",
                        section_id=section_id,
                        iteration=iteration,
                        content={"finding_ids": [str(f.id) for f in items], "result": result},
                    )
                elif status != "applied":
                    reason = result.get("reason") or result.get("summary") or status
                    failed_notes.append(f"第 {items[0].section_seq} 章：{reason}")
                    store.add_event(
                        session,
                        run.id,
                        "fix_rejected" if status == "rejected" else "fix_cannot",
                        f"第 {items[0].section_seq} 章修复未应用（{status}）：{reason}",
                        {"section_id": section_id, "finding_ids": [str(f.id) for f in items], "result": result},
                        level="warn",
                    )
                    store.add_memory(
                        session,
                        run_id,
                        "attempt_note",
                        f"第 {items[0].section_seq} 章修复失败[{status}]：{reason}",
                        section_id=section_id,
                        iteration=iteration,
                        content={"finding_ids": [str(f.id) for f in items], "result": result},
                    )
                store.sync_meta(session, run)

        elapsed = time.perf_counter() - started
        self._update_memory(
            run_id,
            f"自动修复完成：应用 {len(applied_seqs)} 章，未应用/转人工 {len(failed_notes)} 组",
            "修复结果已落库，下一步复核变更章节",
            failed_attempts="\n".join(failed_notes[:6]) if failed_notes else None,
            add_round=True,
        )
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            remaining = list(
                session.scalars(
                    select(AgentFinding).where(
                        AgentFinding.run_id == run_id,
                        AgentFinding.status.in_(("open", "fixing")),
                    )
                )
            )
            remaining_fixable = [
                f
                for f in remaining
                if f.auto_fixable and f.attempts < min(f.max_attempts, max_attempts)
            ]
            stale_notes = [n for n in failed_notes if "版本已变化" in n]
        if applied_any:
            with SessionLocal() as session, session.begin():
                run = session.get(store.WorkflowRun, run_id)
                if run is not None:
                    state = dict(run.state or {})
                    state["round_changed"] = True
                    run.state = state
                    store.sync_meta(session, run)
            self._set_phase(
                run_id,
                "rechecking",
                f"第 {iteration} 轮自动修复完成：应用 {len(applied_seqs)} 章，用时 {elapsed:.1f}s，进入复核",
            )
            return
        if remaining_fixable and not stale_notes:
            # 有被拒绝但还可再试的 finding：留在 fixing，下一轮主循环会再次尝试
            with SessionLocal() as session, session.begin():
                run = session.get(store.WorkflowRun, run_id)
                if run is not None:
                    store.add_event(
                        session,
                        run.id,
                        "fix_retry",
                        f"修复未通过校验，剩余 {len(remaining_fixable)} 条可重试问题",
                        {"count": len(remaining_fixable)},
                        level="warn",
                    )
                    store.sync_meta(session, run)
            time.sleep(0.05)
            return
        if stale_notes:
            self._interrupt(
                run_id,
                kind="finding_needs_user",
                title="正文在修复期间被修改",
                message="章节版本已变化，自动修复已放弃本次修改。请确认正文当前内容后继续（可重新审查并继续）。",
                payload={"reason": "stale_version"},
                options=[
                    {"action": "continue", "label": "已确认，重新审查"},
                    {"action": "cancel", "label": "停止并保留当前稿"},
                ],
            )
            return
        self._route_after_review(run_id)

    # ------------------------------------------------------------------ rechecking
    def _phase_rechecking(self, run_id: UUID, usage: store.RunUsage) -> None:
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            tender_id = run.tender_id
            state = dict(run.state or {})
            changed_seqs = [int(s) for s in (state.get("changed_seqs") or [])]
            before_fps = list(state.get("before_fix_fps") or [])
        self.report(89, "复核变更章节与规则检查")
        if not changed_seqs:
            # 中断恢复时可能已没有待复核章节：直接按现有审查台账流转，不重复全量审查、不消耗轮次
            self._route_after_review(run_id)
            return
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            extract = pipeline.read_artifact(tender_id, "extract") or {}
            outline = pipeline.read_artifact(tender_id, "outline") or {}
            gen = pipeline._gen_from_session(session, tender_id)
            pipeline._save(tender_id, "gen", gen)
            report = pipeline._refresh_checks(
                session,
                tender_id,
                extract,
                outline,
                gen,
                content_changed=False,
                mark_ai_review_stale=False,
            )
            run.iteration = int(run.iteration or 0) + 1
            state = dict(run.state or {})
            state["changed_seqs"] = []
            run.state = state
            iteration = run.iteration
            must_fix_now = int((getattr(report, "stats", {}) or {}).get("must_fix", 0) or 0)
            rule_sync = rule_findings.sync_rule_findings(
                session,
                run.id,
                tender_id,
                iteration=iteration,
                max_attempts=int(self.cfg.agent_max_fix_attempts_per_finding),
            )
            store.add_event(
                session,
                run.id,
                "rechecks_finished",
                f"第 {iteration} 轮复核前规则重算完成：必须修 {must_fix_now} 项（可自动修复 {rule_sync['auto_fixable']} 项，需补资料/人工 {rule_sync['manual']} 项）",
                {"iteration": iteration, "must_fix": must_fix_now, "rule_sync": rule_sync},
            )
            store.sync_meta(session, run)
        decisions, conflicts, decision_text = self._run_decision_text(run_id)
        _, _, _, bidder_text, _ = self._load_common(tender_id)
        self.report(90, f"复审变更章节：第 {'、'.join(str(s) for s in changed_seqs)} 章")
        result = review.review_sections(
            tender_id=tender_id,
            run_id=run_id,
            cfg=self.cfg,
            usage=usage,
            bidder_text=bidder_text,
            decisions=decisions,
            conflicts=conflicts,
            seqs=changed_seqs,
            iteration=iteration,
            max_attempts=int(self.cfg.agent_max_fix_attempts_per_finding),
        )
        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            counts = store.finding_counts(session, run_id)
            findings = list(session.scalars(select(AgentFinding).where(AgentFinding.run_id == run_id)))
            open_fps = sorted(
                f.fingerprint
                for f in findings
                if f.status in ("open", "fixing") and f.auto_fixable
            )
            state = dict(run.state or {})
            no_progress = int(state.get("no_progress_rounds") or 0)
            if before_fps and open_fps == sorted(before_fps):
                no_progress += 1
            else:
                no_progress = 0
            state["no_progress_rounds"] = no_progress
            run.state = state
            store.add_event(
                session,
                run.id,
                "recheck_reviewed",
                f"第 {iteration} 轮复核：复审 {len(result.get('reviewed_seqs') or [])} 章，验证通过 {result.get('verified', 0)} 条，新增/复发 {result.get('new', 0) + result.get('reopened', 0)} 条",
                {"iteration": iteration, "result": result, "counts": counts, "no_progress_rounds": no_progress},
            )
            store.sync_meta(session, run)
        self._update_memory(
            run_id,
            f"第 {iteration} 轮复核完成：验证通过 {result.get('verified', 0)} 条，仍待处理 {counts['open']} 条可自动修复 / {counts['needs_user']} 条待人工",
            "变更章节复审结束，准备下一轮修复或定稿",
            add_round=True,
        )
        if no_progress >= int(self.cfg.agent_max_no_progress_rounds):
            self._interrupt(
                run_id,
                kind="no_progress",
                title="连续多轮修复没有明显进展",
                message=f"已连续 {no_progress} 轮没有消除同一批问题，继续重试大概率无效，建议人工看一下或接受现状。",
                payload={"iteration": iteration, "no_progress_rounds": no_progress},
                options=[
                    {"action": "continue", "label": "忽略未修问题并继续"},
                    {"action": "cancel", "label": "停止并保留当前稿"},
                ],
            )
            return
        self._route_after_review(run_id)

    # ------------------------------------------------------------------ finalizing
    def _auto_fill_safe(self, tender_id: UUID) -> dict[str, Any]:
        """定稿前用投标人资料/台账自动回填高置信度占位，低置信度仍留给人工确认。"""
        choice_result = pipeline.apply_profile_choices(tender_id)
        total_sections = int(choice_result.get("sections", 0))
        total_replaced = int(choice_result.get("replaced", 0))
        # apply_fills 会顺带规整拆行占位，规整后可能合并出新的可填槽位；补扫直到不再变化。
        for _ in range(3):
            with SessionLocal() as session:
                from app.services import bidder_profiles

                bidder = bidder_profiles.profile_for_tender(session, tender_id)
                profile = (
                    {key: str(getattr(bidder, key) or "") for key in fill.PROFILE_FIELDS}
                    if bidder is not None
                    else {}
                )
                facts: dict[str, str] = {}
                for fact in session.scalars(select(TenderFact).where(TenderFact.tender_id == tender_id)):
                    value = (fact.value or "").strip()
                    if not value:
                        continue
                    unit = (fact.unit or "").strip()
                    if unit and unit not in value:
                        value = f"{value} {unit}"
                    facts[fact.fact_key] = value
                tender_row = session.get(Tender, tender_id)
                quote = ((tender_row.meta or {}).get("quote") or {}) if tender_row is not None else {}
                rows = list(
                    session.scalars(
                        select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
                    )
                )
                placeholders = find_placeholders(rows, patterns=self.cfg.placeholder_patterns, limit=2000)
            suggestions = fill.suggest(placeholders, profile, facts, quote=quote)
            items = [
                {
                    "section_id": item["section_id"],
                    "block_index": item.get("block_index"),
                    "row": item.get("row"),
                    "col": item.get("col"),
                    "pattern": item["pattern"],
                    "occurrence": item.get("occurrence", 0),
                    "offset": item.get("offset"),
                    "value": item["value"],
                }
                for item in suggestions
                if (item.get("confidence") == "high" or item.get("field") == "date")
                and item.get("value")
            ]
            if not items:
                break
            filled = pipeline.apply_fills(tender_id, items)
            if not filled.get("replaced"):
                break
            total_sections += int(filled.get("sections", 0))
            total_replaced += int(filled.get("replaced", 0))
        return {"sections": total_sections, "replaced": total_replaced}

    def _phase_finalizing(self, run_id: UUID) -> None:
        self.report(97, "定稿检查：规则、审查与待填项")
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            tender_id = run.tender_id
        filled = self._auto_fill_safe(tender_id)
        if filled.get("replaced"):
            with SessionLocal() as session, session.begin():
                store.add_event(
                    session,
                    run_id,
                    "autofill_applied",
                    f"定稿前自动回填 {filled.get('replaced', 0)} 处高置信度/日期占位（{filled.get('sections', 0)} 章）",
                    {"sections": filled.get("sections", 0), "replaced": filled.get("replaced", 0)},
                )
        with SessionLocal() as session:
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            state = dict(run.state or {})
            allow_rule = bool(state.get("allow_rule_blockers"))
            allow_placeholder = bool(state.get("allow_placeholders"))
            full_auto = run.mode == "full" and bool(getattr(self.cfg, "agent_full_auto_defer_residual", True))
        missing_fields: list[str] = []
        with SessionLocal() as session:
            from app.services import bidder_profiles

            bidder = bidder_profiles.profile_for_tender(session, tender_id)
            rows = list(session.scalars(select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)))
            findings = list(session.scalars(select(AgentFinding).where(AgentFinding.run_id == run_id)))
        if bidder is not None:
            for attr, label in context.BIDDER_FIELDS[:4] + (
                ("authorized_rep", "授权代表"),
                ("phone", "联系电话"),
            ):
                if not str(getattr(bidder, attr, "") or "").strip():
                    missing_fields.append(label)
        needs_user = [f for f in findings if f.status == "needs_user" and f.severity in ("high", "medium")]
        if needs_user and not full_auto:
            self._interrupt(
                run_id,
                kind="finding_needs_user",
                title="仍有人工确认事项未处理",
                message=f"还有 {len(needs_user)} 条中/高风险问题需要「接受不改」或按建议补资料/人工修改后再定稿（含规则问题与审查建议）。",
                payload={
                    "findings": [
                        {"id": str(f.id), "section_seq": f.section_seq, "severity": f.severity, "issue": f.issue}
                        for f in needs_user[:12]
                    ]
                },
                options=[
                    {"action": "continue", "label": "已处理，继续定稿"},
                    {"action": "cancel", "label": "停止并保留当前稿"},
                ],
            )
            return
        if missing_fields and not allow_placeholder and not full_auto:
            self._interrupt(
                run_id,
                kind="missing_bidder_info",
                title="投标人资料尚未补全",
                message=f"以下资料仍为空：{'、'.join(missing_fields)}。可到「投标人资料」补充，或选择忽略并继续（导出时可能出现待填占位）。",
                payload={"missing_fields": missing_fields},
                options=[
                    {"action": "continue", "label": "忽略并继续"},
                    {"action": "cancel", "label": "停止并保留当前稿"},
                ],
            )
            return

        with SessionLocal() as session, session.begin():
            run = session.get(store.WorkflowRun, run_id)
            if run is None:
                return
            extract = pipeline.read_artifact(tender_id, "extract") or {}
            outline = pipeline.read_artifact(tender_id, "outline") or {}
            gen = pipeline._gen_from_session(session, tender_id)
            pipeline._save(tender_id, "gen", gen)
            report = pipeline._refresh_checks(
                session,
                tender_id,
                extract,
                outline,
                gen,
                content_changed=False,
                mark_ai_review_stale=False,
            )
            run_findings = list(
                session.scalars(select(AgentFinding).where(AgentFinding.run_id == run.id))
            )
            resolved = orchestrator.resolve_passed_rule_findings(run_findings, report)
            if resolved:
                resolved_ids = {str(f.id) for f in resolved}
                deferred_ids = [
                    str(x)
                    for x in (dict(run.state or {}).get("auto_deferred_ids") or [])
                    if str(x) not in resolved_ids
                ]
                if deferred_ids or "auto_deferred_ids" in (run.state or {}):
                    final_state = dict(run.state or {})
                    final_state["auto_deferred_ids"] = deferred_ids
                    final_state["auto_deferred_count"] = len(deferred_ids)
                    run.state = final_state
                store.add_event(
                    session,
                    run.id,
                    "rule_findings_resolved",
                    f"定稿复核：{len(resolved)} 条规则问题已通过当前检查，自动标记为已解决",
                    {"finding_ids": sorted(resolved_ids)},
                )
            stats = getattr(report, "stats", {}) or {}
            must_fix = int(stats.get("must_fix", 0) if isinstance(stats, dict) else 0)
            unverifiable = int(stats.get("unverifiable", 0) if isinstance(stats, dict) else 0)
            placeholder_rows = find_placeholders(rows, patterns=self.cfg.placeholder_patterns, limit=200)
            placeholder_count = len(placeholder_rows)

            if must_fix > 0 and not allow_rule and not full_auto:
                must_issues = []
                for result in getattr(report, "results", []) or []:
                    state_value = getattr(getattr(result, "state", None), "value", str(getattr(result, "state", "")))
                    if state_value == "must_fix":
                        must_issues.append(
                            {
                                "rule_id": getattr(result, "rule_id", ""),
                                "message": getattr(result, "message", ""),
                                "reason": getattr(result, "reason", ""),
                            }
                        )
                accepted_rule_fps = {
                    f.fingerprint
                    for f in findings
                    if (f.source or "review") == "rule" and f.status == "accepted"
                }
                # R21/R24 的告警和待填清单是同一件事：有占位符时只弹一次待填中断
                effective = [
                    issue
                    for issue in must_issues
                    if rule_findings.finding_fingerprint(issue["rule_id"]) not in accepted_rule_fps
                    and (
                        issue["rule_id"] not in ("R21", "R24")
                        or (not allow_placeholder and placeholder_count == 0)
                    )
                ]
                if effective:
                    store.raise_interrupt(
                        session,
                        run,
                        kind="rule_blockers",
                        title="规则检查仍有必须修项",
                        message=f"规则检查还有 {len(effective)} 项必须修问题，建议到「检查」页处理后再导出；也可以选择忽略并完成流程（导出前仍会提示）。",
                        payload={"must_fix": len(effective), "issues": effective[:12]},
                        options=[
                            {"action": "continue", "label": "忽略并完成流程"},
                            {"action": "cancel", "label": "停止并保留当前稿"},
                        ],
                    )
                    store.sync_meta(session, run)
                    return

            if placeholder_count > 0 and not allow_placeholder and not full_auto:
                store.raise_interrupt(
                    session,
                    run,
                    kind="missing_bidder_info",
                    title="正文里还有待填写项",
                    message=f"正文中发现 {placeholder_count} 处待填写/占位内容。可到「大纲与正文」补充，或选择忽略并继续。",
                    payload={
                        "count": placeholder_count,
                        "items": [
                            {
                                "section_seq": getattr(p, "seq", None),
                                "title": getattr(p, "title", ""),
                                "pattern": getattr(p, "pattern", None),
                                "excerpt": getattr(p, "snippet", None),
                            }
                            for p in placeholder_rows[:12]
                        ],
                    },
                    options=[
                        {"action": "continue", "label": "忽略并继续"},
                        {"action": "cancel", "label": "停止并保留当前稿"},
                    ],
                )
                store.sync_meta(session, run)
                return

            counts = store.finding_counts(session, run_id)
            tender = session.get(Tender, tender_id)
            if tender is not None:
                tender.status = "ready"
            run.status = "awaiting_export"
            run.phase = "finalizing"
            state = dict(run.state or {})
            state["current_phase"] = "finalizing"
            deferred_count = int(state.get("auto_deferred_count") or 0)
            state["final_stats"] = {
                "must_fix": must_fix,
                "unverifiable": unverifiable,
                "placeholders": placeholder_count,
                "open_findings": counts["open"],
                "needs_user": counts["needs_user"],
                "auto_deferred": deferred_count,
                "verified": counts["verified"],
                "wont_fix": counts["wont_fix"],
            }
            run.state = state
            run.pause_reason = None
            run.paused_at = None
            run.finished_at = store.utcnow()
            run.summary = (
                f"AI 流程完成：规则必须修 {must_fix} 项、无法核验 {unverifiable} 项；"
                f"审查验证通过 {counts['verified']} 条、保留不改 {counts['wont_fix']} 条、待人工 {counts['needs_user']} 条"
                f"{f'（全自动模式已暂存待人工复核 {deferred_count} 条）' if deferred_count else ''}；"
                f"待填写 {placeholder_count} 处。导出仍需你手动确认。"
            )
            store.add_event(
                session,
                run.id,
                "run_finished",
                run.summary,
                {
                    "must_fix": must_fix,
                    "unverifiable": unverifiable,
                    "placeholders": placeholder_count,
                    "counts": counts,
                },
            )
            store.add_memory(
                session,
                run_id,
                "run_summary",
                run.summary[:600],
                content={"final_stats": state["final_stats"], "counts": counts},
            )
            store.sync_meta(session, run)


def outline_strategy_label(strategy: str | None) -> str:
    return {
        "llm": "模型写作",
        "template": "模板生成",
        "quoted": "原文照录",
        "heading": "保留标题",
        "placeholder": "占位",
    }.get(str(strategy or ""), "已有")


def run_workflow_job(run_id: UUID, report: Callable[[float, str], None] | None = None) -> None:
    WorkflowRunner(report=report).run(run_id)