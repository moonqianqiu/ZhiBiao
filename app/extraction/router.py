"""按章节标题把页面路由到六个抽取模块。

路由允许重叠：否决条款既在"投标人须知"，也在"评标办法"里。
"""

from __future__ import annotations

from app.parsing.dto import ParsedSection, ParsedTender

KEYWORDS: dict[str, tuple[str, ...]] = {
    "basic": ("前附表", "招标公告", "投标邀请", "招标条件", "项目概况"),
    "qualification": ("资格",),
    "scoring": ("评标", "评审因素", "评审", "评分"),
    "submission": ("投标人须知", "供应商须知", "投标供应商须知", "投标文件的组成", "投标文件编制"),
    "reject": ("否决", "废标", "无效", "评标", "须知"),
    "format": ("投标文件格式", "格式"),
}

MAX_PAGES_PER_MODULE = 60
BASIC_FRONT_PAGES = 10


def _range_pages(sections: list[ParsedSection]) -> list[tuple[ParsedSection, range]]:
    """章节页码区间。

    一级书签常常只占章名所在的那一页，真正的正文挂在更深的二级书签下
    （如「第八章 投标文件格式」p60 目录页 + 「一、投标函」p61 起）。
    所以向后并入紧随其后的更深层级子章节，直到遇到同级或更浅的标题为止。
    """
    out: list[tuple[ParsedSection, range]] = []
    for i, sec in enumerate(sections):
        end = sec.end_page
        for nxt in sections[i + 1 :]:
            if nxt.level <= sec.level:
                break
            end = max(end, nxt.end_page)
        out.append((sec, range(sec.start_page, end + 1)))
    return out


def route(parsed: ParsedTender) -> dict[str, list[int]]:
    routes: dict[str, list[int]] = {name: [] for name in KEYWORDS}
    texts = {p.page_no: (p.text or "") for p in parsed.pages}
    toc_pages = set(parsed.toc_pages or [])
    for sec, pages in _range_pages(parsed.sections):
        title = sec.title
        for name, words in KEYWORDS.items():
            if name == "format" and "合同" in title:
                continue  # "合同条款及格式"不是投标文件格式章
            if any(w in title for w in words):
                routes[name].extend(pages)
        # 前附表一般就在"投标人须知"开头几页：基本信息、资格条件都在这里
        if "须知" in title:
            front = range(sec.start_page, min(sec.start_page + BASIC_FRONT_PAGES, sec.end_page + 1))
            routes["basic"].extend(front)
            routes["qualification"].extend(front)
        # 政府采购/工程招标公告里常单独写「二、申请人的资格要求」，
        # 这些页不属于「资格」命名章节，但资格模块必须读到。
        if any(w in title for w in ("招标公告", "招标邀请", "投标邀请", "招标条件")):
            page_list = list(pages)
            for idx, page_no in enumerate(page_list):
                if page_no in toc_pages:
                    continue
                text = texts.get(page_no, "")
                if ("资格要求" in text or "资格条件" in text) and "......" not in text:
                    # 资格要求标题常在页尾，正文跨到后一两页；一起送入窗口避免截断
                    tail = page_list[idx : idx + 3]
                    routes["qualification"].extend(p for p in tail if p not in toc_pages)

    # basic 至少要覆盖封面后的前几页，避免标题里没关键词时抽不到项目名
    routes["basic"].extend(range(1, min(4, parsed.page_count + 1)))

    for name, pages in routes.items():
        routes[name] = sorted(set(p for p in pages if 1 <= p <= parsed.page_count))[
            :MAX_PAGES_PER_MODULE
        ]
    return routes
