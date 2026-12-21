"""主 Agent 动态调度：根据问题台账、进展与预算决定下一阶段，而不再机械走固定顺序。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import store
from app.core.models import AgentFinding, WorkflowRun


@dataclass
class Decision:
    action: str
    phase: str | None = None
    reason: str = ""
    payload: dict[str, Any] = field(default_factory=dict)


def _counts(findings: list[AgentFinding]) -> dict[str, int]:
    return {
        "open_fixable": sum(
            1 for f in findings if f.status in ("open", "fixing") and f.auto_fixable
        ),
        "open_total": sum(1 for f in findings if f.status in ("open", "fixing")),
        "needs_user": sum(
            1 for f in findings if f.status == "needs_user" and f.severity in ("high", "medium")
        ),
        "verified": sum(1 for f in findings if f.status == "verified"),
        "fixed_candidate": sum(1 for f in findings if f.status == "fixed_candidate"),
        "rule": sum(1 for f in findings if (f.source or "review") == "rule"),
        "review": sum(1 for f in findings if (f.source or "review") == "review"),
    }


def decide_next_action(session: Session, run: WorkflowRun, cfg: Any) -> Decision:
    """主 Agent 的调度核心：固定阶段的入口都收敛到这里，由台账事实决定下一步。"""
    findings = list(session.scalars(select(AgentFinding).where(AgentFinding.run_id == run.id)))
    counts = _counts(findings)
    state = dict(run.state or {})
    max_attempts = int(cfg.agent_max_fix_attempts_per_finding)
    open_fixable = [
        f
        for f in findings
        if f.status in ("open", "fixing")
        and f.auto_fixable
        and f.attempts < min(f.max_attempts, max_attempts)
    ]
    iteration = int(run.iteration or 0)
    limit = int(run.max_iterations or cfg.agent_max_iterations)
    hard_limit = max(limit, int(getattr(cfg, "agent_hard_max_iterations", 12) or 12))
    full_auto = str(getattr(run, "mode", "") or "") == "full" and bool(
        getattr(cfg, "agent_full_auto_defer_residual", True)
    )

    def _defer(reason: str, **extra: Any) -> Decision:
        return Decision(
            action="finalize",
            phase="finalizing",
            reason=reason,
            payload={"auto_defer": True, "iteration": iteration, **counts, **extra},
        )

    if open_fixable:
        no_progress = int(state.get("no_progress_rounds") or 0)
        if no_progress >= int(cfg.agent_max_no_progress_rounds):
            if full_auto:
                return _defer(
                    f"全自动模式：连续 {no_progress} 轮无进展，保留 {len(open_fixable)} 条未修项为待人工复核并自动收束定稿"
                )
            return Decision(
                action="pause_no_progress",
                reason=f"连续 {no_progress} 轮没有消除同一批问题",
                payload={"iteration": iteration, "no_progress_rounds": no_progress, **counts},
            )
        if iteration >= limit:
            # 有进展就自动续轮，避免“明明还在变好却被轮次上限打断”；无进展或到硬上限才请用户决定
            progressed = bool(state.get("round_changed")) and no_progress == 0
            if progressed and limit < hard_limit:
                new_limit = min(hard_limit, limit + max(1, int(getattr(cfg, "agent_iteration_step", 1) or 1)))
                return Decision(
                    action="extend_rounds",
                    phase="fixing",
                    reason=f"第 {iteration} 轮已实际修复章节，自动把轮次上限从 {limit} 提高到 {new_limit} 继续收敛",
                    payload={"iteration": iteration, "old_limit": limit, "new_limit": new_limit, **counts},
                )
            if full_auto:
                return _defer(
                    f"全自动模式：已达到修复轮次上限 {limit}，保留 {len(open_fixable)} 条未修项为待人工复核并自动收束定稿",
                    limit=limit,
                    hard_limit=hard_limit,
                )
            return Decision(
                action="pause_max_iterations",
                reason=(
                    f"已完成 {iteration} 轮，达到硬上限 {limit}，仍有 {len(open_fixable)} 条可自动修复问题"
                    if limit >= hard_limit
                    else f"已完成 {iteration} 轮且最近一轮没有产生实际修复，仍有 {len(open_fixable)} 条可自动修复问题"
                ),
                payload={
                    "iteration": iteration,
                    "limit": limit,
                    "hard_limit": hard_limit,
                    "open_findings": [
                        {"id": str(f.id), "section_seq": f.section_seq, "severity": f.severity, "issue": f.issue}
                        for f in open_fixable[:12]
                    ],
                    **counts,
                },
            )
        return Decision(
            action="fix",
            phase="fixing",
            reason=f"台账中还有 {len(open_fixable)} 条可自动修复问题，交给修复子 Agent（支持只读工具核对后生成补丁）",
            payload={"iteration": iteration, **counts},
        )
    if counts["needs_user"] > 0:
        if full_auto:
            return _defer(
                f"全自动模式：{counts['needs_user']} 条中/高风险问题无自动修复方案，记录为待人工复核并自动继续定稿"
            )
        return Decision(
            action="ask_user",
            reason=f"有 {counts['needs_user']} 条中/高风险问题不适合自动修改，交由用户确认或人工处理",
            payload=counts,
        )
    return Decision(
        action="finalize",
        phase="finalizing",
        reason="问题台账已收敛：无可自动修复项，也无待人工确认的中/高风险项，进入定稿检查",
        payload={**counts, "iteration": iteration},
    )


def log_decision(session: Session, run: WorkflowRun, decision: Decision) -> None:
    store.add_event(
        session,
        run.id,
        "main_agent_decision",
        f"主 Agent 决策：{decision.reason}",
        {
            "action": decision.action,
            "phase": decision.phase,
            "reason": decision.reason,
            "payload": decision.payload,
        },
    )