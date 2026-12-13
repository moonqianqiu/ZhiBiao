"""R16 分项报价之和与总价不符。

容差用相对比例（config.price_sum_tolerance_ratio），默认 0.5%。
分项里有解析不出来的 → unverifiable，指明是哪一项，不硬算。
"""

from __future__ import annotations

from decimal import Decimal

from app.config import get_settings
from app.rules._text import parse_money
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext


class PriceSumMismatchRule:
    id = "R16"
    title = "分项之和与总价不符"
    severity = "blocker"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        if ctx.price is None or not ctx.price.items:
            return [unknown(self.id, "没有分项报价数据")]
        total = parse_money(ctx.price.total)
        if total is None:
            return [unknown(self.id, "投标总价缺失或无法解析")]

        amounts: list[Decimal] = []
        bad: list[str] = []
        for raw in ctx.price.items:
            value = parse_money(raw)
            if value is None:
                bad.append(raw)
            else:
                amounts.append(value)
        if bad:
            return [unknown(self.id, f"有 {len(bad)} 项分项报价无法解析：{bad[:3]}")]

        s = sum(amounts, Decimal(0))
        if total == 0:
            return [unknown(self.id, "投标总价为 0，无法计算比例偏差")]
        ratio = abs(s - total) / total
        if ratio > Decimal(str(get_settings().price_sum_tolerance_ratio)):
            return [
                fix(
                    self.id,
                    f"分项合计 {s:,.2f} 元与总价 {total:,.2f} 元不一致，偏差 {ratio:.2%}",
                    severity=self.severity,
                    suggestion="核对分项报价表，统一到同一版报价；修正处按招标文件要求签字盖章",
                )
            ]
        return []


rule = PriceSumMismatchRule()
