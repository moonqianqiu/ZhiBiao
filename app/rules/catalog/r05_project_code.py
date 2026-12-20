"""R05 项目编号缺失或不一致。

编号比名称更容易抄错：封面、投标函、开标一览表各写一遍，数字差一位就废。
台账有编号时，正文里至少出现一次；出现“项目编号：”字段时必须能对上。
"""

from __future__ import annotations

import re

from app.config import get_settings
from app.rules._text import labeled_values, same_name, snippet
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext


class ProjectCodeMismatchRule:
    id = "R05"
    title = "项目编号缺失或不一致"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        expected = ctx.fact_value("project_code")
        if not expected:
            return [
                unknown(
                    self.id,
                    "台账未抽到项目编号，无法核对；若招标文件本身未给编号"
                    "（如只注明“以交易系统生成编号为准”），此项可视为不适用",
                )
            ]
        text = ctx.full_text()
        if not same_name(expected, text) and expected.replace(" ", "") not in text.replace(" ", ""):
            return [
                fix(
                    self.id,
                    f"正文未出现项目编号「{expected}」",
                    suggestion="在封面、投标函、开标一览表等位置补上项目编号，确保与招标文件一致",
                )
            ]

        out: list[RuleResult] = []
        for value in labeled_values(text, ("项目编号", "招标编号", "采购项目编号")):
            # 照录的招标文件格式里常见“项目编号：____（标段）的政府采购活动”这类空白占位，
            # 冒号后同一行的残句不含任何字母数字，不是编号，别当“编号不一致”报。
            if not re.search(r"[A-Za-z0-9]", value):
                continue
            if same_name(value, expected):
                continue
            idx = text.find(value)
            out.append(
                fix(
                    self.id,
                    f"正文项目编号「{value}」与台账「{expected}」不一致",
                    quote=snippet(text, max(0, idx), max(0, idx) + len(value)),
                    suggestion="逐处核对，以招标文件前附表编号为准",
                )
            )
            if len(out) >= get_settings().check_max_issues_per_rule:
                break
        return out


rule = ProjectCodeMismatchRule()
