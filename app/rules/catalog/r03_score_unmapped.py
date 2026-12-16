"""R03 评分项没有对应章节。

只看映射关系（score_item_ids），不看正文好坏——正文质量归 R02 和生成阶段管。

体检场景没有映射表，只有“按文字估”的近似映射；向量语义那档只输出**疑似**
（`ctx.score_suspects`）。疑似不写 pass：向量在真实标注上的 AUC 只有 0.73，
拿来判“有章节”等于替用户宣布一个不成立的事实，所以降成“无法核验 + 指出相似章节”。

没抽到分值的条目（`max_score is None`）也不报缺章节：招标文件的评标办法里，
“报价唯一性”“公平竞争”“附加条件”“其他无效情形”这类是废标/否决条款，
本来就不需要写章节去应答；抽取时它们常和评分项混在一起，而且大多没有分值。
拿“没写章节”去报它们：仿真标书对照 S1 一次就假报 9 条，S1 自家成品也假报 3 条。
所以这类降成无法核验并写明原因，让人工看一眼它到底是不是评分项。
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
            if item.max_score is None:
                # 没抽到分值：可能是否决条款/评审规则，也可能是抽取漏了分值。
                # 不判“缺章节”（会大面积假报），也不当成通过——留给人工定夺。
                out.append(
                    unknown(
                        self.id,
                        f"「{item.factor}」没抽到该项分值，可能是否决条款或评审规则而非评分项，"
                        "无法核验是否需要在标书里应答",
                    )
                )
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
