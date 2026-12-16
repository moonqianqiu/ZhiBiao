"""R10 业绩数量不足。

只做能落地的部分：从评分标准/台账里抓“近 N 年 N 个业绩”的硬要求，
再看标书里有没有承接业绩的章节。具体合同份数需要业绩素材库，当前判无法核验。
"""

from __future__ import annotations

import re

from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

REQ = re.compile(r"(?:不少于|至少|达到)?\s*(\d{1,2})\s*(?:个|项|份)[^。\n]{0,12}业绩")
REQ2 = re.compile(r"业绩[^。\n]{0,12}(\d{1,2})\s*(?:个|项|份)")


class PerformanceShortRule:
    id = "R10"
    title = "业绩数量不足"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        text = "\n".join(f"{s.factor} {s.standard}" for s in ctx.score_items if s.kind == "score")
        text += "\n" + (ctx.fact_value("qualification_summary") or "")
        required = None
        for pattern in (REQ, REQ2):
            m = pattern.search(text)
            if m:
                required = int(m.group(1))
                break
        if required is None:
            return []

        chapters = [s for s in ctx.sections if "业绩" in s.title and len(s.body) >= 50]
        if not chapters:
            return [
                fix(
                    self.id,
                    f"招标文件要求 {required} 个业绩，标书没有承接业绩的章节",
                    suggestion="新增业绩章节，按“项目名称/合同金额/完成时间/证明材料”逐项列明",
                )
            ]

        valid = [p for p in ctx.performances if p.name.strip() and p.proof.strip()]
        if not valid:
            return [
                unknown(
                    self.id,
                    f"要求 {required} 个业绩，正文有业绩章节，但业绩素材库里没有“项目名称 + 证明材料”齐全的记录",
                )
            ]
        if len(valid) < required:
            names = "、".join(p.name for p in valid[:5])
            return [
                fix(
                    self.id,
                    f"招标文件要求 {required} 个业绩，业绩素材库只有 {len(valid)} 个：{names}",
                    suggestion="补充合同关键页/验收证明，或在业绩章中替换为满足数量的项目",
                )
            ]
        return []


rule = PerformanceShortRule()
