"""R14 承诺事项缺失。

投标函/声明函里应有投标有效期、履约担保、质量目标等承诺；一个“承诺”都没有，
要么是章节漏了，要么是模板没填。具体条款是否齐全仍需人工对照招标文件。
"""

from __future__ import annotations

from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext

KEYWORDS = ("投标有效期", "履约担保", "质量目标", "工期", "售后服务")


class CommitmentMissingRule:
    id = "R14"
    title = "承诺事项缺失"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        text = ctx.full_text()
        if "承诺" not in text:
            return [
                fix(
                    self.id,
                    "全文未出现任何承诺表述",
                    suggestion="在投标函/声明函中补充投标有效期、履约担保、质量与工期承诺",
                )
            ]
        missing = [k for k in KEYWORDS if k not in text]
        if len(missing) >= 3:
            return [
                fix(
                    self.id,
                    f"承诺事项覆盖不足，缺少：{'、'.join(missing)}",
                    suggestion="按招标文件投标函格式补齐承诺条款，不要只写一句“我方承诺”",
                )
            ]
        return []


rule = CommitmentMissingRule()
