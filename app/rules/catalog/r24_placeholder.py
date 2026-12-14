"""R24 占位符未替换。

【待填写】、XXX、____、{{变量}} 之类留在成稿里，交出去就是事故。
按“多个章节”聚合成一条：每个章节一条会把检查页刷屏，具体位置由待填清单负责。
quoted 章节不豁免：照抄的格式页里如果有下划线占位，照样得填。
"""

from __future__ import annotations

from app.config import get_settings
from app.rules._text import chapter_lister, snippet
from app.rules.base import RuleResult, fix
from app.rules.context import CheckContext


class PlaceholderRule:
    id = "R24"
    title = "占位符未替换"
    # 占位符不阻塞导出：模板章/台账缺字段本来就该留【待填写】并进待填清单。
    # "模型写得太少"由 R02 管，"占位没补"由待填清单管，不要拿 blocker 重复表达同一件事。
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        settings = get_settings()
        hits: list[tuple[object, str, int]] = []
        for sec in ctx.sections:
            body = sec.body or ""
            for pattern in settings.placeholder_patterns:
                idx = body.find(pattern)
                if idx >= 0:
                    hits.append((sec, pattern, idx))
                    break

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
