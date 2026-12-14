"""自查表：把一次检查的结论导成可交付的 docx。

两份东西定位不同：
- 投标文件正文是给评委看的；
- 自查表是给自己（或投标负责人）看的——哪条没过、卡在哪一页、还差哪些占位符。

所以它不复刻正文版式，只求“打印出来能当核对单用”：一页摘要，后面四张表（必须修、无法核验、待填清单、逐条明细）。
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from app.export.docx import (
    BODY_FONT,
    BODY_SIZE,
    _add_table,
    _header_footer,
    _page_setup,
    _run,
    _set_font,
)

STATE_TEXT = {
    "pass": "通过",
    "must_fix": "必须修",
    "unverifiable": "无法核验",
}
SEVERITY_TEXT = {"blocker": "阻断", "major": "重要", "minor": "提示"}


def _para(doc: Document, text: str, *, size: Pt = BODY_SIZE, bold: bool = False, center=False):
    para = doc.add_paragraph()
    para.paragraph_format.space_before = Pt(2)
    para.paragraph_format.space_after = Pt(6)
    para.paragraph_format.first_line_indent = Pt(0)
    if center:
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(para, text, BODY_FONT, size, bold=bold)
    return para


def _styles(doc: Document) -> None:
    _set_font(doc.styles["Normal"], BODY_FONT, BODY_SIZE)
    h2 = doc.styles["Heading 2"]
    _set_font(h2, "黑体", Pt(13), bold=True)
    h2.font.color.rgb = RGBColor(0, 0, 0)
    fmt = h2.paragraph_format
    fmt.space_before = Pt(14)
    fmt.space_after = Pt(6)
    fmt.first_line_indent = Pt(0)
    fmt.page_break_before = False
    fmt.keep_with_next = True


def _conclusion(payload: dict[str, Any]) -> str:
    stats = payload.get("stats") or {}
    must_fix = int(stats.get("must_fix") or 0)
    unverifiable = int(stats.get("unverifiable") or 0)
    blockers = int(payload.get("blockers") or 0)
    if blockers:
        return f"暂不可提交：还有 {blockers} 条阻断项，必须先修完才能导出正式标书。"
    if must_fix:
        tail = f"，另有 {unverifiable} 条无法核验" if unverifiable else ""
        return f"可以导出，但建议先处理 {must_fix} 条必须修{tail}。"
    if unverifiable:
        return f"没有必须修项，有 {unverifiable} 条无法核验，建议补齐数据后重跑一次。"
    return "本次检查全部通过，可以提交。"


def _matches(item: dict[str, Any], state: str) -> bool:
    return item.get("state") == state


def build_report(payload: dict[str, Any], meta: dict[str, str], out_path: str | Path) -> Path:
    """payload 见 ``app.services.checkreport.build_payload``；meta 给页眉用。"""
    doc = Document()
    _styles(doc)
    section = doc.sections[0]
    _page_setup(section)
    _header_footer(section, meta, label="自查表")

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_before = Pt(0)
    title.paragraph_format.space_after = Pt(4)
    _run(title, "投标文件自查表", "黑体", Pt(20), bold=True)

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.paragraph_format.space_after = Pt(14)
    _run(
        sub,
        f"{meta.get('project_name') or '（未抽到项目名称）'}　{date.today().strftime('%Y-%m-%d')}",
        BODY_FONT,
        Pt(11),
    )

    stats = payload.get("stats") or {}
    issues = list(payload.get("issues") or [])
    tender = payload.get("tender") or {}
    rules = int(stats.get("rules") or len(issues))
    checks = int(stats.get("checks") or len(issues))
    rule_text = f"{rules} 条" if rules == checks else f"{rules} 条，已判定 {checks} 条"
    rows = [
        ["项目", meta.get("project_name") or "—"],
        ["招标文件", str(tender.get("filename") or "—")],
        ["检查项", rule_text],
        [
            "三态统计",
            f"通过 {stats.get('pass', 0)} · 必须修 {stats.get('must_fix', 0)} · 无法核验 {stats.get('unverifiable', 0)}",
        ],
        ["阻断项", f"{int(payload.get('blockers') or 0)} 条"],
        ["结论", _conclusion(payload)],
        ["生成时间", datetime.now().strftime("%Y年%m月%d日 %H:%M")],
    ]
    _add_table(doc, [["项目", "内容"]] + rows, col_weights=[2.6, 9.4])

    # 一、必须修
    doc.add_heading("一、必须修", level=2)
    must = [i for i in issues if _matches(i, "must_fix")]
    if not must:
        _para(doc, "没有必须修项。")
    else:
        _para(doc, "按严重度排序：阻断项不修完不能导出；其余建议提交前处理。")
        table = [["规则", "检查项", "程度", "位置", "问题", "怎么改"]]
        order = {"blocker": 0, "major": 1, "minor": 2}
        for item in sorted(must, key=lambda i: (order.get(i.get("severity"), 9), i.get("rule_id") or "")):
            table.append(
                [
                    str(item.get("rule_id") or ""),
                    str(item.get("title") or ""),
                    SEVERITY_TEXT.get(str(item.get("severity")), str(item.get("severity") or "")),
                    _where(item),
                    str(item.get("message") or ""),
                    str(item.get("suggestion") or "—"),
                ]
            )
        _add_table(doc, table, col_weights=[1.2, 2.8, 1.0, 2.9, 4.0, 3.6])

    # 二、无法核验
    doc.add_heading("二、无法核验", level=2)
    unknown = [i for i in issues if _matches(i, "unverifiable")]
    if not unknown:
        _para(doc, "没有无法核验项。")
    else:
        _para(doc, "这些条款缺数据、判不准，不计为通过；补齐后重跑一次即可消除。")
        table = [["规则", "检查项", "为什么判不了"]]
        for item in unknown:
            table.append(
                [
                    str(item.get("rule_id") or ""),
                    str(item.get("title") or ""),
                    str(item.get("reason") or "—"),
                ]
            )
        _add_table(doc, table, col_weights=[1.4, 3.6, 10.0])

    # 三、待填清单
    doc.add_heading("三、待填清单", level=2)
    placeholders = list(payload.get("placeholders") or [])
    total = sum(int(p.get("count") or 0) for p in placeholders)
    if not placeholders:
        _para(doc, "正文里没有残留占位符。")
    else:
        _para(doc, f"正文仍残留 {total} 处占位符，按章节汇总（同一章的不同位置列在一行里）：")
        table = [["章节", "处数", "待填位置（占位符）"]]
        by_chapter: dict[str, list[dict[str, Any]]] = {}
        for p in placeholders:
            by_chapter.setdefault(str(p.get("title") or "—"), []).append(p)
        for chapter, items in by_chapter.items():
            cells: list[str] = []
            for p in items:
                count = int(p.get("count") or 1)
                piece = f"{p.get('location') or ''}（{p.get('pattern') or ''}）"
                cells.append(f"{piece}×{count}" if count > 1 else piece)
            table.append([chapter, str(sum(int(p.get("count") or 1) for p in items)), "；".join(cells)])
        _add_table(doc, table, col_weights=[3.6, 1.2, 10.2])

    # 四、逐条明细
    doc.add_heading("四、24 条逐条明细", level=2)
    table = [["规则", "检查项", "结论", "说明"]]
    for item in issues:
        detail = item.get("message") or ""
        if _matches(item, "unverifiable"):
            detail = item.get("reason") or detail
        elif _matches(item, "pass"):
            detail = ""
        table.append(
            [
                str(item.get("rule_id") or ""),
                str(item.get("title") or ""),
                STATE_TEXT.get(str(item.get("state")), str(item.get("state") or "")),
                str(detail or "—"),
            ]
        )
    _add_table(doc, table, col_weights=[1.3, 3.9, 1.9, 8.3])

    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def _where(item: dict[str, Any]) -> str:
    """位置：两处以内写章名，多处只写章号（章名在“问题”里已经列了）；都没有就写全书。"""
    locs = [loc for loc in (item.get("locations") or []) if loc.get("seq")]
    if locs:
        if len(locs) <= 2:
            parts = []
            for loc in locs:
                seq, title = loc.get("seq"), str(loc.get("title") or "")
                parts.append(f"第 {seq} 章《{title}》" if 0 < len(title) <= 10 else f"第 {seq} 章")
            return "、".join(parts)
        return f"第 {locs[0]['seq']}、{locs[1]['seq']} 章等 {len(locs)} 章"
    if item.get("page"):
        return f"第 {item['page']} 页"
    return "全文"