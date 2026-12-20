"""R09 资质证书缺失。

台账抽到了资质要求（qualification_summary）时，正文至少要出现资质等级/类别关键词；
台账没有这项就判无法核验，不凭空规定企业该有什么证书。
"""

from __future__ import annotations

from app.rules._text import squash
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext


class QualificationMissingRule:
    id = "R09"
    title = "资质证书缺失"
    severity = "blocker"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        summary = ctx.fact_value("qualification_summary")
        if not summary:
            return [unknown(self.id, "台账未抽到资质要求，无法确定应附证书")]
        if not any(k in summary for k in ("资质", "许可证", "营业执照", "总承包", "专业承包", "等级证书", "执业资格")):
            # qualification_summary 被误抽成开标携带材料/分包/投标有效期等程序性条款时，不能当资质要求判必须修
            return [unknown(self.id, "台账资质要求未包含明确的资质等级或证书信息，无法核验")]
        text = squash(ctx.full_text())
        key = squash(summary)
        if key and key in text:
            return []
        # 长句要求常被拆开写，退一步看“总承包/专业承包/资质等级”这几个核心词
        for term in ("总承包", "专业承包", "资质等级", "资质证书", "安全生产许可证"):
            if term in text:
                return []
        return [
            fix(
                self.id,
                f"正文未响应资质要求「{summary}」",
                suggestion="在资格证明章节附资质证书扫描件，并在正文写明等级与类别",
            )
        ]


rule = QualificationMissingRule()
