"""R21 签字盖章未落实。

提示项：签字/盖章位置仍是【待填写】、下划线或空括号，导出的 docx 不能直接盖章。
按“多个章节”聚合成一条，具体位置留给待填清单，避免整页签字栏刷屏。
"""

from __future__ import annotations

import re

from app.rules._text import chapter_lister, snippet
from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext

PATTERN = re.compile(r"(?:签字|盖章|签章)[^\n]{0,24}(?:【待填写[^】]*】|__{2,}|（\s*）|\(\s*\))")


class SignatureRule:
    id = "R21"
    title = "签字盖章未落实"
    severity = "minor"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        hits = [(sec, m) for sec in ctx.sections if (m := PATTERN.search(sec.body or ""))]
        if not hits:
            return []
        first, match = hits[0]
        names = chapter_lister([s.title for s, _ in hits])
        return [
            fix(
                self.id,
                f"{len(hits)} 个章节的签字/盖章位置未落实：{names}",
                severity=self.severity,
                section_id=first.id,
                quote=snippet(first.body, match.start(), match.end()),
                suggestion="打印后手签并加盖单位公章/电子印章；日期与签名要同一天",
                locations=[
                    {"section_id": sec.id, "hint": snippet(sec.body, m.start(), m.end())}
                    for sec, m in hits
                ],
            )
        ]


rule = SignatureRule()
