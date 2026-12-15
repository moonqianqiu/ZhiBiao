"""R03 评分项没有对应章节。

只看映射关系（score_item_ids），不看正文好坏——正文质量归 R02 和生成阶段管。

体检场景没有映射表，只有“按文字估”的近似映射；向量语义那档只输出**疑似**
（`ctx.score_suspects`）。疑似不写 pass：向量在真实标注上的 AUC 只有 0.73，
拿来判“有章节”等于替用户宣布一个不成立的事实，所以降成“无法核验 + 指出相似章节”。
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
            suspect = ctx.score_suspects.get(item.id)
            if suspect:
                out.append(
                    unknown(
                        self.id,
                        f"评分项「{item.factor}」找不到明确对应的章节，但{suspect}"
                        "——语义相近不等于真的写了，请人工翻一眼",
                    )
                )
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
