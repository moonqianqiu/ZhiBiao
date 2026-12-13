"""R22 自损表述。

标书里写"我公司不具备""无法满足""放弃"这类话，等于自己交枪。
quoted 章节（照抄招标文件）豁免——原文里当然会有这些词。

一个章节只报一次，避免同一段话刷出十条。
"""

from __future__ import annotations

from app.config import get_settings
from app.rules._text import snippet
from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext


class SelfDamageRule:
    id = "R22"
    title = "自损表述"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        settings = get_settings()
        patterns = settings.self_damage_patterns
        out: list[RuleResult] = []

        for sec in ctx.sections:
            if sec.is_quoted or not sec.body:
                continue
            hit = next((p for p in patterns if p in sec.body), None)
            if hit is None:
                continue
            idx = sec.body.find(hit)
            out.append(
                fix(
                    self.id,
                    f"章节「{sec.title}」出现自损表述：{hit}",
                    severity=self.severity,
                    section_id=sec.id,
                    quote=snippet(sec.body, idx, idx + len(hit)),
                    suggestion="改写为正向表述，或删除该句；确属客观限制的，用“满足/优于”标准的方式重写",
                )
            )
            if len(out) >= settings.check_max_issues_per_rule:
                break
        return out


rule = SelfDamageRule()
