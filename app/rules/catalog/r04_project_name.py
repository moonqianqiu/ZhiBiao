"""R04 项目名称不一致。

台账里的 project_name 是基准；正文里凡是写了“项目名称：XXX”的地方都要能对得上。
一处也没写不算“不一致”，留给 R01/R05 去管缺失；这里只抓自相矛盾。
"""

from __future__ import annotations

from app.config import get_settings
from app.rules._text import labeled_values, same_name, snippet
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext


class ProjectNameMismatchRule:
    id = "R04"
    title = "项目名称不一致"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        expected = ctx.fact_value("project_name")
        if not expected:
            return [unknown(self.id, "台账未抽到项目名称，无法核对")]
        text = ctx.full_text()
        values = labeled_values(text, ("项目名称", "项目名"))
        if not values:
            return []

        out: list[RuleResult] = []
        seen: set[str] = set()
        for value in values:
            if same_name(value, expected) or value in seen:
                continue
            seen.add(value)
            idx = text.find(value)
            out.append(
                fix(
                    self.id,
                    f"正文项目名称「{value}」与台账「{expected}」不一致",
                    quote=snippet(text, max(0, idx), max(0, idx) + len(value)),
                    suggestion="以招标文件封面/前附表为准统一全文名称，避免评审认为投错项目",
                )
            )
            if len(out) >= get_settings().check_max_issues_per_rule:
                break
        return out


rule = ProjectNameMismatchRule()
