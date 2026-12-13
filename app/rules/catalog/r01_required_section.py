"""R01 必备章节缺失。

比对来源：招标文件"投标文件格式"章抽到的一级标题（ctx.required_sections）。
招标文件没这一章 → 判 unverifiable，不猜必备清单。
"""

from __future__ import annotations

from app.config import get_settings
from app.rules._text import normalize_title
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext


class RequiredSectionRule:
    id = "R01"
    title = "必备章节缺失"
    severity = "blocker"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        if not ctx.required_sections:
            return [unknown(self.id, "招标文件未抽到投标文件格式章，无法确定必备章节")]
        if not ctx.sections:
            return [unknown(self.id, "标书尚未生成任何章节")]

        norm_titles = [t for t in (normalize_title(s.title) for s in ctx.sections) if t]

        out: list[RuleResult] = []
        limit = get_settings().check_max_issues_per_rule
        for req in ctx.required_sections:
            key = normalize_title(req)
            if len(key) < 2:
                continue
            if any(key in t or t in key for t in norm_titles):
                continue
            out.append(
                fix(
                    self.id,
                    f"缺少必备章节「{req}」",
                    severity=self.severity,
                    suggestion="按招标文件格式要求的顺序补建该章",
                )
            )
            if len(out) >= limit:
                break
        return out


rule = RequiredSectionRule()
