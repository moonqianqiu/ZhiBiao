"""R18 目录与标题不一致。

目录由导出阶段按章节树生成，文本层看不到最终目录；能确定的是章节标题是否重复、
是否为空。重复标题会让 Word 目录出现两条同名条目，按 must_fix 提示。
"""

from __future__ import annotations

from collections import Counter

from app.rules._text import normalize_title
from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext


class TocTitleMismatchRule:
    id = "R18"
    title = "目录与标题不一致"
    severity = "minor"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        counts = Counter(normalize_title(s.title) for s in ctx.sections if s.title.strip())
        duplicates = [t for t, n in counts.items() if n > 1 and t]
        out: list[RuleResult] = []
        for title in duplicates[:5]:
            out.append(
                fix(
                    self.id,
                    f"章节标题「{title}」重复出现，生成的目录会出现同名条目",
                    suggestion="合并重复章节或改成可区分的标题，再重新生成目录",
                )
            )
        return out


rule = TocTitleMismatchRule()
