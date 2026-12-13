"""R03 评分项没有对应章节。

只看映射关系（score_item_ids），不看正文好坏——正文质量归 R02 和生成阶段管。
"""

from __future__ import annotations

from app.config import get_settings
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext
from app.rules.scoring import is_respondable


class ScoreItemUnmappedRule:
    id = "R03"
    title = "评分项无对应章节"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        if not ctx.score_items:
            return [unknown(self.id, "招标文件未抽到评分项")]
        if not ctx.sections:
            return [unknown(self.id, "标书尚未生成任何章节")]

        mapped: set[int] = set()
        for s in ctx.sections:
            mapped.update(s.score_item_ids)

        out: list[RuleResult] = []
        limit = get_settings().check_max_issues_per_rule
        for item in ctx.score_items:
            if item.id in mapped or not is_respondable(item.factor, item.standard):
                continue
            out.append(
                fix(
                    self.id,
                    f"评分项「{item.factor}」没有对应章节，评审时拿不到分",
                    section_id=None,
                    page=item.page,
                    suggestion="把该评分因素的应答内容挂到具体章节，或在映射表里标为不适用",
                )
            )
            if len(out) >= limit:
                break
        return out


rule = ScoreItemUnmappedRule()
