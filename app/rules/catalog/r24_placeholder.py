"""R24 占位符未替换。

【待填写】、XXX、____、{{变量}} 之类留在成稿里，交出去就是事故。
按“多个章节”聚合成一条：每个章节一条会把检查页刷屏，具体位置由待填清单负责。
quoted 章节不豁免：照抄的格式页里如果有下划线占位，照样得填。

唯一的例外是签字盖章位：“投标人（盖章）：________” 是留给手签/盖红章的正常版式，
真实投标件每一处都长这样，判成占位符等于每份标书都报红。这类空位归 R21 管，
R24 只认非签字行的下划线。
"""

from __future__ import annotations

import re

from app.config import get_settings
from app.rules._text import chapter_lister, snippet
from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext
from app.services.placeholders import find_tokens

# 纯空位记号：出现“签字/盖章”字样时不算待填（章位由 R21 判）
_SIGN_WORDS = re.compile(r"签字|盖章|签章|公章")


def _is_blank_mark(token: str) -> bool:
    return bool(token) and all(ch in "_＿*" for ch in token)


def _first_placeholder(body: str, patterns: tuple[str, ...]) -> tuple[str, int] | None:
    """与待填清单共用空位识别；签字行里的纯下划线空位留给 R21。"""
    for start, end, token, _ in find_tokens(body, patterns):
        line_start = body.rfind("\n", 0, start) + 1
        line_end = body.find("\n", end)
        if line_end < 0:
            line_end = len(body)
        line = body[line_start:line_end]
        if _is_blank_mark(token) and _SIGN_WORDS.search(line):
            continue
        return token, start
    return None


class PlaceholderRule:
    id = "R24"
    title = "占位符未替换"
    # 占位符不阻塞导出：模板章/台账缺字段本来就该留【待填写】并进待填清单。
    # "模型写得太少"由 R02 管，"占位没补"由待填清单管，不要拿 blocker 重复表达同一件事。
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        patterns = get_settings().placeholder_patterns
        hits: list[tuple[object, str, int]] = []
        for sec in ctx.sections:
            found = _first_placeholder(sec.body or "", patterns)
            if found:
                hits.append((sec, found[0], found[1]))

        if not hits:
            return []

        first, pattern, idx = hits[0]
        names = chapter_lister([s.title for s, _, _ in hits])
        return [
            fix(
                self.id,
                f"{len(hits)} 个章节残留占位符（首个 {pattern}）：{names}",
                severity=self.severity,
                section_id=first.id,
                quote=snippet(first.body, idx, idx + len(pattern)),
                suggestion="已计入待填清单，导出前逐条补齐；模板章可直接在检查页填入",
                locations=[
                    {"section_id": sec.id, "hint": snippet(sec.body, at, at + len(pat))}
                    for sec, pat, at in hits
                ],
            )
        ]


rule = PlaceholderRule()
