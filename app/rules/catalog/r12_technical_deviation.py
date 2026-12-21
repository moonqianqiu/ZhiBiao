"""R12 技术参数负偏离。

技术参数是项目级对照表：参数项 / 招标要求 / 投标响应 / 偏离结论。
有负偏离就是确定缺陷；结论没填或填“待核”的，判无法核验，不替用户猜。
"""

from __future__ import annotations

import re

from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

_QUANTITATIVE_REQ = re.compile(r"[≥≤＞＜]|不少于|不低于|不小于|不大于|不超过|至少|以上|以内|规格|尺寸")

NORMALIZE = {
    "none": "none",
    "无偏离": "none",
    "positive": "positive",
    "正偏离": "positive",
    "negative": "negative",
    "负偏离": "negative",
    "unknown": "unknown",
    "待核": "unknown",
}

# 偏离表/参数响应表可能叫「技术指标偏离表」「采购需求偏离表」「服务要求响应与偏差表」；
# 章名只含“技术方案”的施工组织章节不是对照表，优先级要低于这些表格章节。
_STRONG_TITLE_TERMS = (
    "偏离表",
    "偏差表",
    "响应表",
    "响应与偏差",
    "技术参数",
    "技术指标",
    "技术规格",
    "参数响应",
    "参数偏离",
    "采购需求",
    "需求偏离",
    "要求响应",
)


def _title_score(title: str) -> int:
    score = 0
    if "偏离表" in title or "偏差表" in title:
        score += 3
    if "响应表" in title:
        score += 2
    if any(k in title for k in ("技术参数", "技术指标", "技术规格", "参数响应", "参数偏离")):
        score += 3
    if "采购需求" in title or "需求偏离" in title or "要求响应" in title or "响应与偏差" in title:
        score += 2
    if "技术" in title or "参数" in title:
        score += 1
    return score


def _find_chapter(sections: list) -> object | None:
    candidates = []
    for index, sec in enumerate(sections):
        title = (sec.title or "").strip()
        if not title or "封面" in title or "目录" in title:
            continue
        score = _title_score(title)
        if score == 0:
            continue
        if not (any(k in title for k in _STRONG_TITLE_TERMS) or "技术" in title or "参数" in title):
            continue
        candidates.append((score, -index, sec))
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[0], item[1]))[2]


class TechnicalDeviationRule:
    id = "R12"
    title = "技术参数负偏离"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        rows = [x for x in ctx.tech_params if x.item.strip()]
        chapter = _find_chapter(ctx.sections)
        if chapter is None:
            # 施工类招标常把技术标准并入施工组织设计，没有独立参数对照表；
            # 若提取到的仅是执行标准/规范类非量化条款，按“不适用”处理，
            # 不把缺少参数表章节误报成待人工判定。
            if rows and not any(_QUANTITATIVE_REQ.search(x.required or "") for x in rows):
                return []
            return [unknown(self.id, "标书没有技术参数章节")]

        if not rows:
            # 「施工组织设计与技术方案」这类纯技术方案章不是参数对照表；
            # 施工类招标没有技术参数偏离表时，本规则不适用，别拿“对照表为空”报无法判定。
            if _title_score(chapter.title or "") < 2:
                return []
            return [unknown(self.id, "技术参数对照表为空，无法判断负偏离", section_id=chapter.id)]

        negatives: list[str] = []
        unclear: list[str] = []
        for row in rows:
            deviation = NORMALIZE.get((row.deviation or "").strip(), "unknown")
            if deviation == "negative":
                negatives.append(row.item.strip())
            elif deviation == "unknown":
                unclear.append(row.item.strip())

        if negatives:
            return [
                fix(
                    self.id,
                    f"有 {len(negatives)} 项技术参数负偏离：{'、'.join(negatives[:5])}",
                    suggestion="调整产品选型或投标响应值，确保不低于招标文件技术要求",
                    section_id=chapter.id,
                )
            ]
        if unclear:
            return [
                unknown(
                    self.id,
                    f"有 {len(unclear)} 项技术参数偏离结论未填：{'、'.join(unclear[:5])}",
                    section_id=chapter.id,
                )
            ]
        return []


rule = TechnicalDeviationRule()
