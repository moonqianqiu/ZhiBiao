"""R08 工期或投标有效期前后矛盾。

同一份标书里“工期 180 日历天”和“工期 200 天”同时出现，评审只认最不利的那个。
只比较正文里能抓到的数字；一个都没写就判无法核验。
"""

from __future__ import annotations

import re

from app.config import get_settings
from app.rules._text import snippet
from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext

# 「施工期」不是招标总工期，避免把“主体施工期计划用时 165 日历天”误判为总工期矛盾
DURATION = re.compile(r"(?<!施)工\s*期[^\d\n]{0,12}(\d{1,4})\s*(日历天|天|个月|月)")
VALIDITY = re.compile(r"投标有效期[^\d\n]{0,18}(\d{1,4})\s*(日历天|天|个月|月)")


def _collect(text: str, pattern: re.Pattern[str]) -> list[tuple[str, int, int]]:
    return [(f"{m.group(1)}{m.group(2)}", m.start(), m.end()) for m in pattern.finditer(text)]


class DurationMismatchRule:
    id = "R08"
    title = "工期或有效期前后矛盾"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        text = ctx.full_text()
        out: list[RuleResult] = []
        checked = False

        for label, pattern in (("工期", DURATION), ("投标有效期", VALIDITY)):
            values = _collect(text, pattern)
            if not values:
                continue
            checked = True
            distinct = sorted({v[0] for v in values})
            if len(distinct) <= 1:
                continue
            out.append(
                fix(
                    self.id,
                    f"{label}出现多个值：{'、'.join(distinct)}",
                    quote=snippet(text, values[0][1], values[0][2]),
                    suggestion="统一为招标文件前附表的口径，覆盖投标函、商务偏离表等所有位置",
                )
            )
            if len(out) >= get_settings().check_max_issues_per_rule:
                break

        if not checked:
            return []
        return out


rule = DurationMismatchRule()
