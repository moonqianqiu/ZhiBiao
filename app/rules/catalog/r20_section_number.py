"""R20 章节编号不连续。

只在“所有章节都带一级编号”时检查跳号；混着无编号章节（比如插了一章响应说明）
不硬判，避免把正常增补当成编号错误。序号倒退一定报。
"""

from __future__ import annotations

from app.rules._text import title_number
from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext


class SectionNumberRule:
    id = "R20"
    title = "章节编号不连续"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        numbers = [(s, title_number(s.title)) for s in ctx.sections]
        numbered = [(s, n) for s, n in numbers if n is not None]
        if len(numbered) < 3:
            return []

        for (prev, a), (cur, b) in zip(numbered, numbered[1:]):
            if b < a:
                return [
                    fix(
                        self.id,
                        f"章节编号倒退：{prev.title}（{a}）之后是 {cur.title}（{b}）",
                        section_id=cur.id,
                        suggestion="按阅读顺序重排章节，编号只增不减",
                    )
                ]

        if len(numbered) == len(ctx.sections):
            for (prev, a), (cur, b) in zip(numbered, numbered[1:]):
                if b > a + 1:
                    return [
                        fix(
                            self.id,
                            f"章节编号跳号：{prev.title}（{a}）之后直接到 {cur.title}（{b}）",
                            section_id=cur.id,
                            suggestion="补齐缺失编号或改成连续编号",
                        )
                    ]
        return []


rule = SectionNumberRule()
