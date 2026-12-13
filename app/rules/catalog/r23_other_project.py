"""R23 出现其他项目/单位名称。

要可靠识别“抄错项目”，需要一份当前项目/投标人的别名表，以及排除业绩章节里
合理出现的过往项目。当前上下文没有这份词表，按关键词猜会大量误报，
因此判无法核验，等素材库接入后再做。
"""

from __future__ import annotations

from app.rules.base import RuleResult, unknown
from app.rules.context import CheckContext


class OtherProjectNameRule:
    id = "R23"
    title = "出现其他项目/单位名称"
    severity = "minor"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        return [unknown(self.id, "未建立项目/单位别名表，无法区分业绩项目与抄错项目")]


rule = OtherProjectNameRule()
