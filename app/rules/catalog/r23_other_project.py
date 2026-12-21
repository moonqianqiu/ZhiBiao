"""R23 出现其他项目名称（疑似抄错项目）。

可靠的做法只有强信号：正文里“地名/机构 + 项目/工程”结尾的实体，既不是本项目，
也不在业绩素材库里，才提示人工核对。法规、泛指短语（“北京市建设工程施工现场
管理有关规定”）会大量误报，用后缀排除词挡掉；仍然判不准的一律不报——
这是 minor 提示级规则，宁漏勿扰。
"""

from __future__ import annotations

import re

from app.config import get_settings
from app.rules._text import snippet, squash
from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

# 只有“区/县/镇/乡/街道/开发区/新区”这一级地理词才起头：市级词太宽，
# “北京市建设工程”这类泛指会整片误报。地名段限 2–4 字，避免把动词短语吞进来。
GEO = r"[\u4e00-\u9fa5]{2,4}(?:区|县|镇|乡|街道|开发区|新区|园区)"
CANDIDATE = re.compile(
    rf"(?:{GEO})+[\u4e00-\u9fa5A-Za-z0-9（）()·]{{0,16}}(?:项目|工程)"
)
NOISE = (
    "管理",
    "规定",
    "办法",
    "法律",
    "法规",
    "标准",
    "条例",
    "规范",
    "通知",
    "细则",
    "建设市场",
    "施工现场",
    "行政主管部门",
    # “北京市及密云区关于建设工程文明施工的有关规定”是法规/政策描述，不是项目名
    "关于",
)
INDICATORS = ("本项目", "该项目", "此项目", "本工程", "该工程", "上述项目", "上述工程", "整个项目", "整个工程")
# 地名段起头经常被前面的动词/介词粘住（“施工参照某市某区…”），先剥掉这些字
# “经”不能剥：会把「经开区…」削成「开区…」，与台账里的项目名对不上。
LEADS = set("照据按依对为向将在和与及或以从由把被使让请须应需可要则即并而且又也都还再更最很较略稍已曾正于是令给替朝沿顺着过")
# 这些词说明命中段其实是单位/机构名（如“某开发区总工会及代理机构某工程咨询公司”），不是项目名
ORG_NOISE = (
    "代理机构",
    "有限公司",
    "公司",
    "人民政府",
    "管理局",
    "委员会",
    "事务所",
    "设计院",
    "研究院",
    # 地址/场所描述（“洛阳市偃师区本地服务网点（项目服务网点…”）不是项目名
    "服务网点",
    "网点",
    "服务点",
    "办事处",
)
# 业绩章里出现别家项目名是标准写法（列历史合同），不在这类章节里查其他项目名
# 项目名里几乎不会出现虚词；出现这些字的候选句（“本项目是偃师区城市治理数字化转型的关键工程”）
# 是对项目的描述而不是实体名称，判不准就不报。
FUNCTION_CHARS = set("的是之了着")
PERFORMANCE_TITLES = ("业绩", "案例", "合同", "履约经历", "类似项目")


def _name_key(text: str) -> str:
    """项目名比较用的骨架：去空白标点、去数字与“年”，只留主干。"""
    return re.sub(r"[0-9０-９]", "", squash(text)).replace("年", "")


class OtherProjectNameRule:
    id = "R23"
    title = "出现其他项目/单位名称"
    severity = "minor"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        project = ctx.fact_value("project_name")
        if not project:
            return [unknown(self.id, "台账未抽到项目名称，无法判断正文里哪些是其他项目")]

        whitelist = [_name_key(project)] + [_name_key(p.name) for p in ctx.performances if p.name]
        whitelist = [w for w in whitelist if w]
        limit = get_settings().check_max_issues_per_rule
        out: list[RuleResult] = []
        seen: set[str] = set()

        for sec in ctx.sections:
            if any(word in sec.title for word in PERFORMANCE_TITLES):
                continue
            text = sec.body or ""
            for match in CANDIDATE.finditer(text):
                cand = match.group(0)
                while cand and cand[0] in LEADS:
                    cand = cand[1:]
                cand = cand.lstrip("年")
                if len(cand) < 6:
                    continue
                if any(word in cand for word in NOISE) or any(word in cand for word in ORG_NOISE):
                    continue
                if any(ch in cand for ch in FUNCTION_CHARS):
                    continue
                if any(cand.startswith(word) for word in INDICATORS):
                    continue
                key = _name_key(cand)
                if not key:
                    continue
                # 地名正则会把前面的动词/介词一起吞进来（“针对偃师区…”“确保偃师区…”）：
                # 逐一去掉开头字符再看后缀是否落在本项目/业绩白名单里，命中任意后缀即放过。
                # 太短的后缀（“工程”“道路工程”）任何项目名都沾边，只看够长的骨架。
                suffix_keys = {
                    k for i in range(len(cand)) if len(k := _name_key(cand[i:])) >= 6
                }
                # 正文常把项目名写成「…活动项目 / …工程项目」，比较时把尾部通用词去掉再比一次
                cores = set(suffix_keys) | {
                    base for sk in suffix_keys for base in (sk.removesuffix("项目").removesuffix("工程"),)
                    if len(base) >= 6
                }
                if any(sk in w or w in sk for sk in cores for w in whitelist):
                    continue
                if key in seen:
                    continue
                seen.add(key)
                out.append(
                    fix(
                        self.id,
                        f"正文出现疑似其他项目名称「{cand}」",
                        section_id=sec.id,
                        quote=snippet(text, match.start(), match.end()),
                        suggestion="确认是业绩引用还是误抄；业绩引用请保证素材库里有对应项目，抄错则改回本项目名称",
                    )
                )
                if len(out) >= limit:
                    return out
        return out


rule = OtherProjectNameRule()
