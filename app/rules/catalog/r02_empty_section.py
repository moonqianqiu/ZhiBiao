"""R02 空章 / 正文过短。

只盯模型写的章：quoted 是照抄格式，template 本来就只有表头，placeholder 是缺件说明，
拿字数卡这三类没有意义。目标字数的 40% 是底线，低于底线评审会认为没有实质内容。
"""

from __future__ import annotations

from app.config import get_settings
from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext


class EmptySectionRule:
    id = "R02"
    title = "空章或正文过短"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        settings = get_settings()
        out: list[RuleResult] = []
        for sec in ctx.sections:
            if sec.strategy != "llm" or not sec.body.strip():
                continue
            floor = max(settings.min_body_chars, int(sec.target_words * settings.min_body_ratio))
            if len(sec.body) >= floor:
                continue
            out.append(
                fix(
                    self.id,
                    f"章节「{sec.title}」正文 {len(sec.body)} 字，低于目标 {sec.target_words} 字的 {int(settings.min_body_ratio * 100)}%",
                    section_id=sec.id,
                    suggestion="补充实质内容，或确认该章是否应合并到相邻章节",
                )
            )
            if len(out) >= settings.check_max_issues_per_rule:
                break
        return out


rule = EmptySectionRule()
