"""R06 投标人名称缺失或不一致。

不预设投标人是谁：只检查正文里所有“投标人名称/投标人（盖章）”字段是不是同一个名字。
一个名字都没写 → 无法判定（可能全是盖章位，等人工填）。
"""

from __future__ import annotations

from app.config import get_settings
from app.rules._text import labeled_values, same_name, snippet, squash
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

LABELS = ("投标人名称",)


class BidderNameMismatchRule:
    id = "R06"
    title = "投标人名称缺失或不一致"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        text = ctx.full_text()
        values = [
            v
            for v in labeled_values(text, LABELS, max_len=50)
            if len(squash(v)) >= 2 and not v.startswith(("（", "(")) and "待填写" not in v
        ]
        if not values:
            return []

        base = values[0]
        out: list[RuleResult] = []
        for value in values[1:]:
            if same_name(value, base):
                continue
            idx = text.find(value)
            out.append(
                fix(
                    self.id,
                    f"投标人名称「{value}」与「{base}」不一致",
                    quote=snippet(text, max(0, idx), max(0, idx) + len(value)),
                    suggestion="统一为营业执照上的单位全称，公章、签字页、报价表都要一致",
                )
            )
            if len(out) >= get_settings().check_max_issues_per_rule:
                break
        return out


rule = BidderNameMismatchRule()
