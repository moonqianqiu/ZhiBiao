"""R17 未提供开标一览表。

招标文件格式章列了“开标一览表”时，标书必须有对应章节或正文；
没有就报 blocker——开标现场没有这张表，报价无法唱标。
"""

from __future__ import annotations

from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext


class OpeningSheetRule:
    id = "R17"
    title = "未提供开标一览表"
    severity = "blocker"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        required = any("开标一览表" in t for t in ctx.required_sections)
        in_body = "开标一览表" in ctx.full_text()
        if not required and not in_body:
            return [unknown(self.id, "招标文件未要求开标一览表")]
        if any("开标一览表" in s.title for s in ctx.sections) or in_body:
            return []
        return [
            fix(
                self.id,
                "招标文件要求开标一览表，标书中没有该表",
                suggestion="按招标文件格式补入开标一览表，报价、工期、有效期与投标函保持一致",
            )
        ]


rule = OpeningSheetRule()
