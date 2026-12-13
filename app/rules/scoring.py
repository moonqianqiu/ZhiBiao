"""评分项的判别：哪些行是"投标人能应答的评审因素"。

招标文件的评标办法里混着两类东西：
- 真评分项：施工组织设计、业绩、人员…… 要写章节去应答；
- 程序说明：投标人得分=A+B+C+D、推荐中标候选人、见评标办法前附表……
  这些是评委的操作口径，不该变成章节，也不该按"未映射"报缺陷。

大纲和 R03 必须用同一把尺子，否则会出现"大纲说不用写、检查说漏了"的自相矛盾。
"""

from __future__ import annotations

NOT_RESPONDABLE: tuple[str, ...] = (
    "评分分值计算",
    "投标人得分",
    "推荐中标候选人",
    "形式评审",
    "响应性评审",
    "资格评审",
    "其他要求",
    "其他部分",
    "其他评分因素",
    "评分方法",
    "评标程序",
    "评审程序",
    "见评标办法前附表",
    "串通投标",
    "弄虚作假",
    "评标办法",
)


def is_respondable(factor: str, standard: str = "") -> bool:
    text = f"{factor} {standard}"
    return not any(k in text for k in NOT_RESPONDABLE)
