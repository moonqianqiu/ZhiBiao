"""R12 技术参数负偏离。

技术参数是项目级对照表：参数项 / 招标要求 / 投标响应 / 偏离结论。
有负偏离就是确定缺陷；结论没填或填“待核”的，判无法核验，不替用户猜。
"""

from __future__ import annotations

from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

NORMALIZE = {
    "none": "none",
    "无偏离": "none",
    "positive": "positive",
    "正偏离": "positive",
    "negative": "negative",
    "负偏离": "negative",
    "unknown": "unknown",
    "待核": "unknown",
}


class TechnicalDeviationRule:
    id = "R12"
    title = "技术参数负偏离"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        chapter = next(
            (
                s
                for s in ctx.sections
                if s.title
                and "封面" not in s.title
                and "目录" not in s.title
                and ("技术" in s.title or "参数" in s.title)
            ),
            None,
        )
        if chapter is None:
            return [unknown(self.id, "标书没有技术参数章节")]

        rows = [x for x in ctx.tech_params if x.item.strip()]
        if not rows:
            return [unknown(self.id, "技术参数对照表为空，无法判断负偏离", section_id=chapter.id)]

        negatives: list[str] = []
        unclear: list[str] = []
        for row in rows:
            deviation = NORMALIZE.get((row.deviation or "").strip(), "unknown")
            if deviation == "negative":
                negatives.append(row.item.strip())
            elif deviation == "unknown":
                unclear.append(row.item.strip())

        if negatives:
            return [
                fix(
                    self.id,
                    f"有 {len(negatives)} 项技术参数负偏离：{'、'.join(negatives[:5])}",
                    suggestion="调整产品选型或投标响应值，确保不低于招标文件技术要求",
                    section_id=chapter.id,
                )
            ]
        if unclear:
            return [
                unknown(
                    self.id,
                    f"有 {len(unclear)} 项技术参数偏离结论未填：{'、'.join(unclear[:5])}",
                    section_id=chapter.id,
                )
            ]
        return []


rule = TechnicalDeviationRule()
