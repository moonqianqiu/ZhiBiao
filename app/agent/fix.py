"""修复子 Agent：消费 finding，产出最小补丁，校验后落库并重算检查。"""

from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import tools
from app.agent.context import fix_context_block
from app.config import Settings
from app.core.db import SessionLocal
from app.core.models import AgentFinding, AgentFixAttempt, Section
from app.generation.blocks import split_paragraphs
from app.llm.client import LLMClient, LLMUnavailable
from app.services import pipeline

log = logging.getLogger("zhibiao.agent.fix")
PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "fix.md"

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|万元|元|天|日历天|年|个月|小时|分钟|人|项|分)?")
_COMPACT_RE = re.compile(r"\s+")
# 自动修复不得引入资料中没有的具体履约资源；否则模型会把“自有车辆”换成“合作仓储”继续被审查抓到。
_RESOURCE_RE = re.compile(
    r"(?:自有|租赁|合作|本地化|自建|配备|增派|充足的?)?"
    r"(?:仓储(?:调度)?中心|仓储资源|仓库|物资调度点|调度中心|配送车辆|配送人员|备用运力|运力调配方案|供应商|生产线|厂房)"
)


def _compact(text: str) -> str:
    return _COMPACT_RE.sub("", text or "")


def _unsupported_resource(new_text: str, old_text: str, evidence_text: str) -> str | None:
    evidence = _compact(evidence_text)
    old = _compact(old_text)
    for m in _RESOURCE_RE.finditer(new_text or ""):
        token = _compact(m.group(0))
        if token and token not in evidence and token not in old:
            return m.group(0)
    return None


def _unsupported_number(new_text: str, evidence_text: str, old_text: str) -> str | None:
    """拦截证据里没有的新数字；但“X小时内响应”这类新增服务承诺允许补写。"""
    evidence = _compact(evidence_text)
    old = _compact(old_text)
    for m in _NUMBER_RE.finditer(new_text):
        token = m.group(0).strip()
        if not token:
            continue
        compact_token = _compact(token)
        if compact_token in evidence or compact_token in old:
            continue
        if compact_token.endswith(("小时", "分钟")):
            # 响应/回访/补货时限属于合理服务承诺（含“不超过2小时”写法），允许补齐
            continue
        return token
    return None


def _find_all(haystack: str, needle: str) -> list[int]:
    if not needle:
        return []
    out = []
    start = 0
    while True:
        idx = haystack.find(needle, start)
        if idx < 0:
            break
        out.append(idx)
        start = idx + 1
    return out


def _evidence_text(
    section_body: str,
    extract: dict[str, Any],
    bidder_text: str,
    decision_text: str,
) -> str:
    parts = [section_body, bidder_text, decision_text]
    for f in extract.get("facts") or []:
        if isinstance(f, dict):
            parts.append(f"{f.get('value') or ''} {f.get('unit') or ''}")
    for s in extract.get("scores") or []:
        if isinstance(s, dict):
            parts.append(f"{s.get('factor') or ''} {s.get('standard') or ''} {s.get('max_score') or ''}")
    for r in extract.get("rejects") or []:
        if isinstance(r, dict):
            parts.append(f"{r.get('clause') or ''} {r.get('source_quote') or ''}")
    return "\n".join(parts)


def _validate_new_text(
    *,
    new_text: str,
    old_text: str,
    evidence_text: str,
    cfg: Settings,
    target_words: int,
) -> str | None:
    if not new_text.strip():
        return "new_text 为空"
    if len(new_text) > max(1200, len(old_text) * 4 + 200):
        return "补丁改动范围过大"
    hits = [w for w in (*cfg.gen_banned_words, *cfg.self_damage_patterns) if w in new_text]
    if hits:
        return "修改文本命中禁用词：" + "、".join(sorted(set(hits)))
    unsupported = _unsupported_number(new_text, evidence_text, old_text)
    if unsupported:
        return f"出现证据中没有的新数值：{unsupported}"
    resource = _unsupported_resource(new_text, old_text, evidence_text)
    if resource:
        return f"引入资料中没有的具体资源：{resource}"
    return None


def _record_attempt(
    session: Session,
    *,
    finding: AgentFinding,
    task_id: UUID | None,
    section_id: int,
    before_version: int,
    after_version: int | None = None,
    before_revision_id: int | None = None,
    action: str,
    diff: dict[str, Any],
    used_refs: list[Any],
    status: str,
    reason: str | None = None,
) -> AgentFixAttempt:
    attempt = AgentFixAttempt(
        finding_id=finding.id,
        task_id=task_id,
        section_id=section_id,
        before_version=before_version,
        after_version=after_version,
        before_revision_id=before_revision_id,
        action=action,
        diff=diff,
        used_evidence_refs=used_refs,
        status=status,
        reason=reason,
    )
    session.add(attempt)
    session.flush()
    return attempt


def _prior_attempts (session: Session, finding_ids: list[UUID]) -> str:
    if not finding_ids:
        return ""
    rows = list(
        session.scalars(
            select(AgentFixAttempt)
            .where(AgentFixAttempt.finding_id.in_(finding_ids))
            .order_by(AgentFixAttempt.created_at.desc())
            .limit(6)
        )
    )
    if not rows:
        return ""
    lines = []
    for r in rows:
        summary = (r.diff or {}).get("summary") or r.reason or "（无说明）"
        lines.append(f"- 上次尝试[{r.status}/{r.action}]：{summary[:180]}")
    return "\n".join(lines)


def _run_fix_llm(
    cfg: Settings,
    usage: Any,
    llm: LLMClient | None,
    *,
    extract: dict[str, Any],
    outline: dict[str, Any],
    section_seq: int,
    section_title: str,
    current_body: str,
    finding_payload: list[dict[str, Any]],
    bidder_text: str,
    decision_text: str,
    prior: str,
    tender_id: UUID | None = None,
) -> dict[str, Any]:
    client = llm or LLMClient(cfg, on_usage=usage)
    client.stage = "workflow:fix"
    system = PROMPT_PATH.read_text(encoding="utf-8")
    steps = max(0, int(getattr(cfg, "agent_max_tool_steps", 3) or 3))
    if tender_id is not None and steps:
        system = system + "\n\n" + tools.TOOL_GUIDE.replace("{steps}", str(steps))
    ctx = fix_context_block(
        extract=extract,
        outline=outline,
        seq=section_seq,
        bidder_text=bidder_text,
        decision_text=decision_text,
    )
    prior_block = f"【该问题历史失败尝试】\n{prior}\n\n" if prior else ""
    user = (
        f"{ctx}\n\n"
        f"【当前章节】第 {section_seq} 章《{section_title}》\n"
        f"【当前正文】\n{current_body}\n\n"
        f"【待修复问题（最多处理这些）】\n"
        f"{json.dumps(finding_payload, ensure_ascii=False, indent=2)}\n\n"
        f"{prior_block}请输出严格 JSON 修复结果。"
    )
    trace: list[dict[str, Any]] = []
    try:
        for step in range(steps + 1):
            data = client.call_json(
                system, user, max_tokens=getattr(cfg, "agent_fix_max_tokens", None)
            )
            calls = tools.extract_tool_calls(data) if tender_id is not None and steps else []
            if not calls:
                if trace:
                    data["_tool_trace"] = trace
                return data
            if step >= steps:
                return {
                    "finding_ids": [str(x.get("id")) for x in finding_payload if x.get("id")],
                    "action": "cannot_fix",
                    "summary": "工具调用步数已用完，模型仍未给出修复补丁",
                    "reason_code": "other",
                    "_tool_trace": trace,
                }
            observation, records = tools.execute_tool_calls(tender_id, calls, current_seq=section_seq)
            trace.extend(records)
            user += (
                f"\n\n【工具调用结果 {step + 1}】\n{observation}\n\n"
                "请基于工具结果继续；如信息已足够，请直接输出严格 JSON 修复结果，不要再次调用工具。"
            )
        return {"action": "cannot_fix", "summary": "修复子 Agent 未返回结果", "_tool_trace": trace}
    except LLMUnavailable as exc:
        raise RuntimeError(f"修复模型调用失败：{exc}") from exc


def _evaluate_rewrite(
    candidate: str,
    current_body: str,
    evidence_text: str,
    cfg: Settings,
    target_words: int,
) -> str | None:
    if not candidate:
        return "rewrite_section 缺少 new_body"
    if len(candidate) > max(int(target_words * 3), int(len(current_body) * 1.8) + 400):
        return "rewrite_section 篇幅超出限制"
    if candidate == current_body:
        return "正文没有变化"
    hits = [w for w in (*cfg.gen_banned_words, *cfg.self_damage_patterns) if w in candidate]
    if hits:
        return "重写正文命中禁用词：" + "、".join(sorted(set(hits)))
    unsupported = _unsupported_number(candidate, evidence_text, current_body)
    if unsupported:
        return f"出现证据中没有的新数值：{unsupported}"
    resource = _unsupported_resource(candidate, current_body, evidence_text)
    if resource:
        return f"重写正文引入资料中没有的具体资源：{resource}"
    return None


def _apply_patch_batch(
    patches: list[Any],
    current_body: str,
    evidence_text: str,
    cfg: Settings,
    target_words: int,
) -> tuple[str | None, str, list[dict[str, str]]]:
    if not patches:
        return "patch 结果缺少 patches", current_body, []
    if len(patches) > 3:
        return "patch 数量超过 3 个", current_body, []
    draft = current_body
    applied: list[dict[str, str]] = []
    for idx, patch in enumerate(patches, start=1):
        if not isinstance(patch, dict):
            return f"第 {idx} 个 patch 格式不正确", draft, applied
        old_text = str(patch.get("old_text") or "")
        new_text = str(patch.get("new_text") or "")
        if not old_text:
            return f"第 {idx} 个 patch 缺少 old_text", draft, applied
        positions = _find_all(draft, old_text)
        if len(positions) != 1:
            return (
                f"第 {idx} 个 patch 的 old_text 在当前正文中出现 {len(positions)} 次（需恰好 1 次）",
                draft,
                applied,
            )
        err = _validate_new_text(
            new_text=new_text,
            old_text=old_text,
            evidence_text=evidence_text,
            cfg=cfg,
            target_words=target_words,
        )
        if err:
            return f"第 {idx} 个 patch 未通过校验：{err}", draft, applied
        draft = draft[: positions[0]] + new_text + draft[positions[0] + len(old_text) :]
        applied.append({"old_text": old_text, "new_text": new_text})
    if draft == current_body or not draft.strip():
        return "补丁没有产生有效变更", draft, applied
    if len(draft) > max(int(target_words * 3), int(len(current_body) * 1.8) + 400):
        return "修复后正文长度超出限制", draft, applied
    return None, draft, applied


def _build_candidate(
    action: str,
    raw: dict[str, Any],
    current_body: str,
    evidence_text: str,
    cfg: Settings,
    target_words: int,
) -> tuple[str | None, str, list[dict[str, str]]]:
    if action == "rewrite_section":
        candidate = str(raw.get("new_body") or "").strip()
        rejection = _evaluate_rewrite(candidate, current_body, evidence_text, cfg, target_words)
        if rejection is not None:
            return rejection, current_body, []
        return None, candidate, [{"old_text": current_body, "new_text": candidate}]
    if action == "patch":
        patches = raw.get("patches") if isinstance(raw.get("patches"), list) else []
        rejection, draft, applied = _apply_patch_batch(
            patches, current_body, evidence_text, cfg, target_words
        )
        if rejection is not None:
            return rejection, current_body, []
        return None, draft, applied
    return f"不支持的 action：{action or '空'}", current_body, []


def _record_rejected_findings(
    finding_ids: list[UUID],
    *,
    task_id: UUID | None,
    section_id: int,
    before_version: int,
    action: str,
    diff: dict[str, Any],
    used_refs: list[Any],
    reason: str,
    always_needs_user: bool,
) -> None:
    with SessionLocal() as session, session.begin():
        for f in session.scalars(select(AgentFinding).where(AgentFinding.id.in_(finding_ids))):
            f.attempts += 1
            if always_needs_user or f.attempts >= f.max_attempts:
                f.status = "needs_user"
                f.requires_user_input = True
            _record_attempt(
                session,
                finding=f,
                task_id=task_id,
                section_id=section_id,
                before_version=before_version,
                action=action,
                diff=diff,
                used_refs=used_refs,
                status="rejected",
                reason=reason,
            )


def _apply_fix(
    *,
    tender_id: UUID,
    section_id: int,
    section_seq: int,
    finding_ids: list[UUID],
    task_id: UUID | None,
    before_version: int,
    current_body: str,
    new_body: str,
    action: str,
    summary: str,
    applied_patches: list[dict[str, str]],
    returned_ids: list[str],
    used_refs: list[Any],
    extract: dict[str, Any],
    outline: dict[str, Any],
    elapsed_ms: int,
) -> dict[str, Any]:
    new_blocks = split_paragraphs(new_body)
    with SessionLocal() as session, session.begin():
        row = session.get(Section, section_id)
        if row is None or row.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        if row.version != before_version:
            # 这期间被人工改过：不覆盖，交由主控重新规划
            for f in session.scalars(select(AgentFinding).where(AgentFinding.id.in_(finding_ids))):
                _record_attempt(
                    session,
                    finding=f,
                    task_id=task_id,
                    section_id=section_id,
                    before_version=before_version,
                    action=action,
                    diff={"summary": summary, "patches": applied_patches, "stale": True},
                    used_refs=used_refs,
                    status="failed",
                    reason="章节版本已变化，放弃本次修复",
                )
            return {
                "status": "stale",
                "changed": False,
                "reason": "章节版本已变化",
                "elapsed_ms": elapsed_ms,
            }

        before_revision_id = pipeline._snapshot(session, row, "agent_fix")
        row.blocks = new_blocks
        row.body = new_body
        row.word_count = len(new_body)
        row.blocking_issues = []
        row.version += 1
        after_version = row.version
        session.flush()

        gen = pipeline._gen_from_session(session, tender_id)
        pipeline._save(tender_id, "gen", gen)
        pipeline._refresh_checks(
            session,
            tender_id,
            extract,
            outline,
            gen,
            content_changed=True,
            mark_ai_review_stale=False,
        )

        for f in session.scalars(select(AgentFinding).where(AgentFinding.id.in_(finding_ids))):
            f.attempts += 1
            f.status = "fixed_candidate"
            f.requires_user_input = False
            f.resolved_by_task_id = task_id
            _record_attempt(
                session,
                finding=f,
                task_id=task_id,
                section_id=section_id,
                before_version=before_version,
                after_version=after_version,
                before_revision_id=before_revision_id,
                action=action,
                diff={
                    "summary": summary,
                    "patches": applied_patches,
                    "before_excerpt": current_body[:300],
                    "after_excerpt": new_body[:300],
                    "finding_ids": returned_ids,
                },
                used_refs=used_refs,
                status="applied",
            )
    return {
        "status": "applied",
        "changed": True,
        "action": action,
        "summary": summary or "已应用自动修复",
        "before_version": before_version,
        "after_version": after_version,
        "section_seq": section_seq,
        "patches": applied_patches,
        "elapsed_ms": elapsed_ms,
    }


def fix_findings_group(
    *,
    tender_id: UUID,
    run_id: UUID,
    cfg: Settings,
    usage: Any,
    section_id: int,
    finding_ids: list[UUID],
    task_id: UUID | None,
    extract: dict[str, Any],
    outline: dict[str, Any],
    bidder_text: str,
    decision_text: str,
    llm: LLMClient | None = None,
) -> dict[str, Any]:
    """对同一章节的 1–2 条 finding 发起一次修复；返回 applied / rejected / cannot_fix / error。"""
    started = time.perf_counter()
    with SessionLocal() as session:
        section = session.get(Section, section_id)
        if section is None or section.tender_id != tender_id:
            raise RuntimeError("章节不存在")
        if (section.strategy or "") != "llm":
            return {"status": "policy_blocked", "reason": "仅允许自动修复 llm 章节", "changed": False}
        findings = list(
            session.scalars(
                select(AgentFinding).where(
                    AgentFinding.run_id == run_id, AgentFinding.id.in_(finding_ids)
                )
            )
        )
        if not findings:
            return {"status": "skipped", "reason": "finding 不存在", "changed": False}
        current_body = section.body or ""
        before_version = section.version
        section_seq = section.seq
        section_title = section.title
        target_words = section.target_words or 800
        prior = _prior_attempts(session, [f.id for f in findings])
        finding_payload = [
            {
                "id": str(f.id),
                "severity": f.severity,
                "category": f.category,
                "quote": f.quote,
                "issue": f.issue,
                "suggestion": f.suggestion,
            }
            for f in findings
        ]

    raw = _run_fix_llm(
        cfg,
        usage,
        llm,
        extract=extract,
        outline=outline,
        section_seq=section_seq,
        section_title=section_title,
        current_body=current_body,
        finding_payload=finding_payload,
        bidder_text=bidder_text,
        decision_text=decision_text,
        prior=prior,
        tender_id=tender_id,
    )
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    trace_summary = [
        {"name": r.get("name"), "args": r.get("args")}
        for r in (raw.get("_tool_trace") or [])
        if isinstance(r, dict)
    ]

    finding_id_set = {str(f.id) for f in findings}
    returned_ids = [str(x) for x in (raw.get("finding_ids") or []) if str(x) in finding_id_set]
    if not returned_ids:
        returned_ids = list(finding_id_set)
    action = str(raw.get("action") or "").strip()
    summary = str(raw.get("summary") or "").strip()[:400]
    used_refs = raw.get("used_evidence_refs") if isinstance(raw.get("used_evidence_refs"), list) else []

    if action == "cannot_fix":
        reason = summary or str(raw.get("reason_code") or "模型判断无法自动修复")
        _record_rejected_findings(
            finding_ids,
            task_id=task_id,
            section_id=section_id,
            before_version=before_version,
            action="cannot_fix",
            diff={"summary": summary, "finding_ids": returned_ids},
            used_refs=used_refs,
            reason=reason,
            always_needs_user=True,
        )
        return {
            "status": "cannot_fix",
            "changed": False,
            "summary": summary or "模型判断无法自动修复",
            "reason_code": raw.get("reason_code") or "other",
            "elapsed_ms": elapsed_ms,
            "tool_trace": trace_summary,
        }

    evidence_text = _evidence_text(current_body, extract, bidder_text, decision_text)
    rejection, new_body, applied_patches = _build_candidate(
        action, raw, current_body, evidence_text, cfg, target_words
    )
    if rejection is not None:
        raw_patches = raw.get("patches") if isinstance(raw.get("patches"), list) else []
        _record_rejected_findings(
            finding_ids,
            task_id=task_id,
            section_id=section_id,
            before_version=before_version,
            action=action or "invalid",
            diff={
                "summary": summary,
                "patches": raw_patches,
                "rejection": rejection,
                "finding_ids": returned_ids,
            },
            used_refs=used_refs,
            reason=rejection,
            always_needs_user=False,
        )
        return {
            "status": "rejected",
            "changed": False,
            "reason": rejection,
            "summary": summary,
            "elapsed_ms": elapsed_ms,
            "tool_trace": trace_summary,
        }

    result = _apply_fix(
        tender_id=tender_id,
        section_id=section_id,
        section_seq=section_seq,
        finding_ids=finding_ids,
        task_id=task_id,
        before_version=before_version,
        current_body=current_body,
        new_body=new_body,
        action=action,
        summary=summary,
        applied_patches=applied_patches,
        returned_ids=returned_ids,
        used_refs=used_refs,
        extract=extract,
        outline=outline,
        elapsed_ms=elapsed_ms,
    )
    result["tool_trace"] = trace_summary
    return result


def rollback_attempt(tender_id: UUID, attempt_id: UUID) -> dict[str, Any]:
    """回滚一次自动修复：恢复修复前版本，finding 重新打开。"""
    with SessionLocal() as session:
        attempt = session.get(AgentFixAttempt, attempt_id)
        if attempt is None:
            raise RuntimeError("修复记录不存在")
        finding = session.get(AgentFinding, attempt.finding_id)
        if finding is None or finding.tender_id != tender_id:
            raise RuntimeError("修复记录不存在")
        if attempt.status not in ("applied", "verified"):
            raise RuntimeError("这次修复尝试当前不可回滚")
        if not attempt.before_revision_id:
            raise RuntimeError("缺少修复前版本快照，无法回滚")
        section_id = attempt.section_id
        before_revision_id = attempt.before_revision_id

    restored = pipeline.restore_revision(tender_id, section_id, before_revision_id)
    with SessionLocal() as session, session.begin():
        attempt = session.get(AgentFixAttempt, attempt_id)
        finding = session.get(AgentFinding, attempt.finding_id) if attempt else None
        if attempt is not None:
            attempt.status = "rolled_back"
            attempt.reason = "用户手动回滚"
        if finding is not None:
            finding.status = "open"
            finding.requires_user_input = False
        from app.agent import store

        run = session.get(store.WorkflowRun, finding.run_id) if finding is not None else None
        if run is not None:
            store.add_event(
                session,
                run.id,
                "fix_rolled_back",
                f"已回滚第 {restored.get('seq')} 章的一次自动修复",
                {"attempt_id": str(attempt_id), "finding_id": str(finding.id), "section_id": section_id},
                level="warn",
            )
            from app.agent.review import sync_ai_review

            sync_ai_review(session, run.id, tender_id)
        return {"restored": restored, "finding_status": "open"}