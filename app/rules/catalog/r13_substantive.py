"""R13 实质性条款未响应。

有否决清单，说明招标文件画了红线；标书至少要有一处“完全响应/实质性响应”的总声明。
逐条勾稽需要把否决条款与标书条款做成对照表，当前版本做不到，只查总声明。
"""

from __future__ import annotations

from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext


class SubstantiveResponseRule:
    id = "R13"
    title = "实质性条款未响应"
    severity = "blocker"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        if not ctx.reject_items:
            return [unknown(self.id, "招标文件未抽到否决条款，无法确定实质性要求")]
        text = ctx.full_text()
        if "响应" in text and any(k in text for k in ("完全", "实质", "全部", "无偏离")):
            return []
        return [
            fix(
                self.id,
                "标书未对招标文件的实质性条款作出响应声明",
                suggestion="在投标函或响应偏离表中明确“对实质性条款完全响应、无负偏离”",
            )
        ]


rule = SubstantiveResponseRule()
