"""R17 未提供开标一览表。

招标文件格式章列了“开标一览表”时，标书必须有对应章节或正文；
没有就报 blocker——开标现场没有这张表，报价无法唱标。
"""

from __future__ import annotations

import re

from app.rules._text import squash
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

_PARENTHETICAL = re.compile(r"[（(【\[][^）)】\]]*[）)】\]]")
_OPENING_SHEET = re.compile(r"开标.{0,8}一览表|唱标.{0,4}一览表")


def _is_opening_sheet(text: str) -> bool:
    """兼容「开标一览表」「开标（唱标）一览表」「唱标一览表」等写法。"""
    plain = squash(_PARENTHETICAL.sub("", text or ""))
    return bool(_OPENING_SHEET.search(plain))


class OpeningSheetRule:
    id = "R17"
    title = "未提供开标一览表"
    severity = "blocker"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        required = any(_is_opening_sheet(t) for t in ctx.required_sections)
        in_body = _is_opening_sheet(ctx.full_text())
        if not required and not in_body:
            return [unknown(self.id, "招标文件未要求开标一览表")]
        if any(_is_opening_sheet(s.title) for s in ctx.sections) or in_body:
            return []
        return [
            fix(
                self.id,
                "招标文件要求开标一览表，标书中没有该表",
                suggestion="按招标文件格式补入开标一览表，报价、工期、有效期与投标函保持一致",
            )
        ]


rule = OpeningSheetRule()
