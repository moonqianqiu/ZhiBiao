"""R07 金额大小写不一致。

抓成对的“大写 / 小写”金额。中文大写按元、角、分解析；两边都有值才比较，
一边空着属于没填完，交给待填清单，不在这里下结论。
"""

from __future__ import annotations

import re
from decimal import Decimal

from app.rules._text import cn_amount_to_yuan, parse_money, snippet
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

UPPER = re.compile(
    r"(?:人民币)?\s*[（(]\s*大写\s*[）)]\s*[:：]?\s*([零〇壹贰叁肆伍陆柒捌玖拾佰仟万亿圆元角分整]{2,})"
)
LOWER = re.compile(r"[（(]\s*小写\s*[）)]\s*[:：]?\s*[¥￥]?\s*([\d,，.]+)")


class AmountCaseMismatchRule:
    id = "R07"
    title = "金额大小写不一致"
    severity = "blocker"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        text = ctx.full_text()
        uppers = [m for m in UPPER.finditer(text) if "拾" in m.group(1) or "万" in m.group(1)]
        lowers = LOWER.finditer(text)
        lowers = list(lowers)
        if not uppers or not lowers:
            return []

        out: list[RuleResult] = []
        for upper, lower in zip(uppers, lowers):
            upper_value = cn_amount_to_yuan(upper.group(1))
            lower_value = parse_money(lower.group(1))
            if upper_value is None or lower_value is None:
                continue
            if upper_value == lower_value:
                continue
            start = min(upper.start(), lower.start())
            end = max(upper.end(), lower.end())
            out.append(
                fix(
                    self.id,
                    f"金额大小写不一致：大写 {upper_value:,.2f} 元，小写 {lower_value:,.2f} 元",
                    severity=self.severity,
                    quote=snippet(text, start, end, width=12),
                    suggestion="以其中一处为准重写另一处，金额不一致通常直接导致废标",
                )
            )
        return out or []


rule = AmountCaseMismatchRule()
