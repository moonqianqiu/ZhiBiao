"""R15 投标报价超过最高投标限价。

限价取自台账 price_cap，总价取自标书报价（ctx.price.total）。
容差进 config（price_tolerance，默认 1.02），不在这里写死。
任何一个数拿不到 → unverifiable，不猜。
"""

from __future__ import annotations

from decimal import Decimal

from app.config import get_settings
from app.rules._text import parse_money
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext


class PriceOverCapRule:
    id = "R15"
    title = "报价超最高限价"
    severity = "blocker"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        cap_fact = ctx.fact("price_cap")
        if cap_fact is None:
            return [unknown(self.id, "台账里没有可用的最高投标限价（price_cap）")]
        cap = parse_money(cap_fact.amount_text)
        cap_text = cap_fact.amount_text
        # 招标公告偶发排版错误：投资额写“333.370929 万元”，合同估算价却写“333.370929 元”。
        # 当限价数值与预算一致且小得离谱（<1 万）时，按预算的万元口径纠正，避免误报超限价。
        budget_fact = ctx.fact("budget")
        if (
            cap is not None
            and cap < Decimal(10000)
            and budget_fact is not None
            and ("万" in (cap_fact.unit or "") or "万" in (budget_fact.unit or ""))
        ):
            budget_amount = parse_money(budget_fact.amount_text)
            if budget_amount is not None and abs(budget_amount - cap * Decimal(10000)) <= Decimal(1):
                cap = budget_amount
                cap_text = budget_fact.amount_text
        if cap is None:
            return [unknown(self.id, f"最高投标限价无法解析为金额：{cap_fact.amount_text!r}")]

        total_text = ctx.price.total if ctx.price else None
        total = parse_money(total_text)
        if total is None:
            return [unknown(self.id, "标书里没有取到投标总价（投标函大写/小写金额）")]

        settings = get_settings()
        limit = cap * Decimal(str(settings.price_tolerance))
        if total > limit:
            return [
                fix(
                    self.id,
                    f"投标总价 {total:,.2f} 元超过最高投标限价 {cap:,.2f} 元"
                    f"（容差 {settings.price_tolerance:.2f} 倍）",
                    severity=self.severity,
                    page=cap_fact.page,
                    quote=f"最高投标限价：{cap_text}",
                    suggestion="下调报价至限价以内，并同步修改分项报价表与开标一览表",
                )
            ]
        return []


rule = PriceOverCapRule()
