"""从招标文件"投标文件格式"章里挑出真正要成章的条目。

格式章会混着"份数""装订""密封""xx 要求"这类规定，它们不是章节。
只留两类：编号型（1-1、2-3-1）和表单型（xx 函/证明/声明/封面/一览表），
并排除带"要求/份数/装订…"的规定性条目。
"""

from __future__ import annotations

import re

from pydantic import BaseModel

_SERIAL_ITEM = re.compile(r"^\d+[-－]\d+")
_SERIAL_PREFIX = re.compile(r"^[\(（]?\s*(?:[一二三四五六七八九十百]+|\d+(?:[-－.]\d+)*)\s*[)）.、:：]?\s*")
# 多标段招标每个标段各列一遍格式清单：「格式一：开标一览表」与「开标一览表」是同一条
_LABELED_PREFIX = re.compile(
    r"^(?:格式|附件)\s*[\(（]?\s*(?:[一二三四五六七八九十百]+|\d+(?:[-－.]\d+)*)"
    r"\s*[)）.、:：-]?\s*[:：、.．]?\s*"
)
_TRAILING_FORMAT_SUFFIX = re.compile(r"格式$")
_TRAILING_NOTE = re.compile(r"[（(][^（()）]*[)）]\s*$")
_FORM_SUFFIXES = (
    "格式", "封面", "声明函", "声明书", "证明文件", "投标函", "授权委托书", "授权书", "报价表", "一览表", "承诺函",
)
# 标题结尾（去掉"（如有）"这类括号备注后）是这些词的才算"表单形状"：
# 「服务要求响应与偏差表」「项目负责人（项目经理）简历表」「报价明细表」都靠它收进来
_FORM_TAIL_SUFFIXES = (
    "表", "格式", "封面", "声明函", "声明书", "证明文件", "证明", "投标函", "授权委托书", "授权书", "承诺函", "函",
    # 「已标价工程量清单」「施工进度网络图」「项目实施方案」「证书扫描件」也是要独立成章的表单；
    # 之前只认“表/函”，这类必填章节被静默过滤，R01 反而显示通过。
    "清单", "图", "方案", "扫描件", "报告",
    # 格式章里的自拟叙述章节同样常见（「质保措施及承诺」「应急预案」「施工组织设计」），
    # 之前因不匹配“表/函/方案”被静默丢弃。
    "措施", "预案", "承诺", "设计",
)

# 这些标题/要求说明是“投标人自行编制”的叙述章，不是照录或填空的固定表单。
_NARRATIVE_TAILS = ("方案", "措施", "预案", "承诺", "设计")
_NARRATIVE_REQUIREMENT_HINTS = (
    "无固定格式",
    "格式自拟",
    "自拟",
    "自行编制",
    "根据采购内容",
    "根据评审因素",
    "根据评分",
    "按评审因素",
)
_SUBFORM_HEADING = re.compile(r"^[（(]\s*[一二三四五六七八九十]+\s*[)）]\s*(.+?)\s*$")
_TABLE_LIKE_SUFFIXES = ("表", "清单", "图", "扫描件")
_NOT_A_SECTION = ("要求", "份数", "装订", "密封", "递交", "语言", "计量单位", "说明", "合同条款", "合同格式")

# 这些表单必须逐字照录招标文件原文（改一个字都可能被认定为不响应）。
QUOTED_KEYWORDS = ("投标函", "声明函", "声明书", "承诺函", "授权委托书", "授权书", "法定代表人身份证明")


def _dedupe_key(title: str) -> str:
    """去掉编号/「格式X：」「附件X：」前缀和末尾「格式」再比：
    '2-1 中小企业证明文件'、'格式一：开标（唱标）一览表'、'投标文件封面格式' 与不带前缀的写法视为同一条。
    """
    core = _SERIAL_PREFIX.sub("", title)
    core = _LABELED_PREFIX.sub("", core).replace(" ", "").replace("　", "")
    trimmed = _TRAILING_FORMAT_SUFFIX.sub("", core)
    trimmed = _TRAILING_NOTE.sub("", trimmed).strip()
    return trimmed if len(trimmed) >= 4 else core


def _has_form_tail(title: str) -> bool:
    core = title.strip()
    while True:
        trimmed = _TRAILING_NOTE.sub("", core).strip()
        if trimmed == core:
            break
        core = trimmed
    return any(core.endswith(k) for k in _FORM_TAIL_SUFFIXES)


class FormItem(BaseModel):
    title: str
    page: int | None = None
    requirement: str = ""


def derive_required_forms(entries: list[FormItem]) -> list[FormItem]:
    picked: list[FormItem] = []
    seen: set[str] = set()
    for item in entries:
        title = item.title.strip()
        if not title:
            continue
        has_form_word = any(k in title for k in _FORM_SUFFIXES)
        form_tail = _has_form_tail(title)
        if not (_SERIAL_ITEM.match(title) or has_form_word or form_tail):
            continue
        if any(k in title for k in _NOT_A_SECTION):
            # 规定性条目里唯一要放行的是「X要求响应与偏差表」这种以表单词结尾的标题：
            # 只命中"要求"、且尾巴确实是表单才收，其它（如"实质性格式要求"）照旧排除
            only_requirement = "要求" in title and all(
                k == "要求" or k not in title for k in _NOT_A_SECTION
            )
            if not (only_requirement and form_tail):
                continue
        key = _dedupe_key(title)
        if key in seen:
            continue
        seen.add(key)
        picked.append(FormItem(title=title, page=item.page, requirement=item.requirement))
    return picked


def expand_subforms(
    entries: list[FormItem], page_texts: dict[int, str]
) -> list[FormItem]:
    """把「四、评审因素和内容响应详情」这类容器拆成下级表单。

    LLM 抽取经常只给一个总标题，总标题下面其实是多张独立响应表
    （如「（一）商务要求响应表」「（二）技术标响应表」）。旧的
    derive_required_forms 会把总标题过滤掉，结果整组必填表凭空消失。
    这里在容器覆盖的页范围里扫描「（一）xxx」小标题，只收表格类表单；
    项目实施方案/售后服务方案等叙述章由评分项章节承接，不重复建章。
    """
    if not page_texts:
        return entries
    out: list[FormItem] = []
    max_page = max(page_texts)
    for index, item in enumerate(entries):
        title = item.title.strip()
        is_container_entry = (
            item.page is not None
            and any(k in title for k in ("响应详情", "评审因素和内容"))
            and not _has_form_tail(title)
        )
        if not is_container_entry:
            out.append(item)
            continue
        next_page = entries[index + 1].page if index + 1 < len(entries) else None
        end = next_page if next_page and next_page > item.page else max_page + 1
        children: list[FormItem] = []
        for page_no in range(item.page, min(end, max_page + 1)):
            for line in (page_texts.get(page_no) or "").splitlines():
                match = _SUBFORM_HEADING.match(line.strip())
                if not match:
                    continue
                child = match.group(1).strip()
                if not any(child.endswith(suffix) for suffix in _TABLE_LIKE_SUFFIXES):
                    continue
                if child and all(child != c.title for c in children):
                    children.append(FormItem(title=child, page=page_no))
        if children:
            out.extend(children)
        else:
            out.append(item)
    return out


def is_narrative_form(title: str, requirement: str = "") -> bool:
    """格式章里标了「无固定格式/自拟」或标题本身就是方案/措施/预案/设计的章节。

    这类章节只是招标文件给出的目录名，不能像投标函那样照录，也不能生成带
    项目名称抬头的空模板；应交由写作分支按评分项展开正文。
    """
    req = requirement or ""
    if any(hint in req for hint in _NARRATIVE_REQUIREMENT_HINTS):
        return True
    core = _dedupe_key(title)
    return any(core.endswith(tail) for tail in _NARRATIVE_TAILS)


def strategy_for_form(title: str, requirement: str = "") -> str:
    """投标函/声明函这类必须照录；封面、一览表、报价表按模板填；自拟章节由模型写。"""
    if is_narrative_form(title, requirement):
        return "llm"
    return "quoted" if any(k in title for k in QUOTED_KEYWORDS) else "template"


def is_container(title: str, all_titles: list[str]) -> bool:
    """格式章里的"总标题"：本身不填内容，正文由下属表单组成。

    只认"X及Y"这种并列总标题，且 X、Y 各自都能在清单里找到对应表单：
    「一、投标函及投标函附录」→「（一）投标函」+「（二）投标函附录」，是容器；
    「（二）投标函附录」本身是具体表单，不是容器。
    """
    core = _dedupe_key(title)
    parts = [p for p in re.split(r"[及和]", core) if len(p) >= 3]
    if len(parts) < 2:
        return False
    others = [_dedupe_key(t) for t in all_titles if t != title]
    return all(any(p in o for o in others) for p in parts)
