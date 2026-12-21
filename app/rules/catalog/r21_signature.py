"""R21 签字盖章未落实。

提示项：签字/盖章位置仍是【待填写】、下划线或空括号，导出的 docx 不能直接盖章。
按“多个章节”聚合成一条，具体位置留给待填清单，避免整页签字栏刷屏。

体检里多一条反证：这一章的页面里检出了红色印章（本地像素识别，`ctx.sealed_section_ids`），
说明人家已经盖过了——扫描件回填时文字层里当然还是空的，不能算“未落实”。
印章只做证据，不判真伪；检出就抵扣对应章节，剩下的照常报。
"""

from __future__ import annotations

import re

from app.rules._text import chapter_lister, snippet
from app.rules.base import RuleResult, State, fix
from app.rules.context import CheckContext

PATTERN = re.compile(
    r"(?:签字|签名|盖章|签章|公章|电子章|印章)[^\n]{0,24}"
    r"(?:【待填写[^】]*】|__{2,}|（\s*）|\(\s*\))"
)
# 只有签章标签、后面没有填写内容的空行，如“投标人（企业电子章）：”
EMPTY_LABEL = re.compile(
    r"^[ \t]*[^：:\n]{0,16}(?:签字|签名|盖章|签章|公章|电子章|印章)"
    r"[^\n：:]{0,6}[：:][ \t]*$",
    re.MULTILINE,
)


def _first_match(body: str) -> re.Match[str] | None:
    return PATTERN.search(body) or EMPTY_LABEL.search(body)


class SignatureRule:
    id = "R21"
    title = "签字盖章未落实"
    severity = "minor"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        hits = [(sec, m) for sec in ctx.sections if (m := _first_match(sec.body or ""))]
        if not hits:
            return []

        sealed = set(ctx.sealed_section_ids)
        stamped = [sec for sec, _ in hits if sec.id in sealed]
        leftover = [(sec, m) for sec, m in hits if sec.id not in sealed]
        if not leftover:
            return [
                RuleResult(
                    rule_id=self.id,
                    state=State.PASS,
                    severity=self.severity,
                    message=f"{len(stamped)} 个章节的签字/盖章位置，页面上已检出红色印章（本地识别）",
                )
            ]

        first, match = leftover[0]
        names = chapter_lister([s.title for s, _ in leftover])
        tail = f"；另有 {len(stamped)} 章页面已检出印章，未计入" if stamped else ""
        return [
            fix(
                self.id,
                f"{len(leftover)} 个章节的签字/盖章位置未落实：{names}{tail}",
                severity=self.severity,
                section_id=first.id,
                quote=snippet(first.body, match.start(), match.end()),
                suggestion="打印后手签并加盖单位公章/电子印章；日期与签名要同一天",
                locations=[
                    {"section_id": sec.id, "hint": snippet(sec.body, m.start(), m.end())}
                    for sec, m in leftover
                ],
            )
        ]


rule = SignatureRule()
