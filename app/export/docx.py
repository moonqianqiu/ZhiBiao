"""docx 导出：内置模板，版式对齐国内投标文件的通行样子。

版面约定（对招标文件"结构等价"，不追求像素复刻）：
- A4，页边距上 2.54 / 下 2.54 / 左 3.0 / 右 2.6 cm；
- 封面独立一节：项目编号、项目名称、投标文件、投标人、日期，无页眉页脚；
- 目录：TOC 域 + 打开时自动更新（settings 里置 updateFields）；
- 正文：每章一个 Heading 1（"第X章 …"，居中、段前分页），段落宋体小四、1.5 倍行距、首行缩进 2 字；
- 表格：Word 原生表格，通栏、表头浅灰底并重复表头，单元格五号、垂直居中、行不跨页；
- 页眉：项目名称 + 投标文件，细线分隔；页脚：第 X 页 共 Y 页；
- 附录：待填清单，按章统计。
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

BODY_FONT = "宋体"
HEAD_FONT = "黑体"
BODY_SIZE = Pt(12)
TABLE_SIZE = Pt(10.5)
PLACEHOLDER = "【待填写】"

_CHAPTER_PREFIX = re.compile(
    r"^(?:第[一二三四五六七八九十百]+[章节]\s*|[（(][一二三四五六七八九十百]+[）)]\s*|[一二三四五六七八九十百]+[、.]\s*|\d+[、.]\s*)"
)
_SUB_HEADING = re.compile(r"^[（(][一二三四五六七八九十百\d]+[）)]")
_FORM_CODE = re.compile(r"^\d+(?:-\d+)+\s*")
_CN_DIGITS = "〇一二三四五六七八九"

_CJK_GAP = re.compile(r"(?<=[\u4e00-\u9fff）】」”’])\s+(?=[\u4e00-\u9fff（【「“‘])")
_DIGIT_GAP = re.compile(r"(?<=[\d.])\s+(?=[\d.%‰])")
_SPACES = re.compile(r"[ \t\u3000]{2,}")
_LABEL_LINE = re.compile(r"^[^：:]{2,10}[：:]$")


def _tidy(text: str) -> str:
    """PDF 抽出来的中文常带断行空格；清掉中文之间、数字之间的空白，避免版面毛糙。"""
    text = _SPACES.sub(" ", text).strip()
    text = _CJK_GAP.sub("", text)
    text = _DIGIT_GAP.sub("", text)
    return text


def _set_font(style_or_run, name: str, size: Pt | None = None, bold: bool | None = None) -> None:
    font = style_or_run.font
    font.name = name
    if size:
        font.size = size
    if bold is not None:
        font.bold = bold
    element = style_or_run.element if hasattr(style_or_run, "element") else style_or_run._element
    rpr = element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    fonts.set(qn("w:eastAsia"), name)


def _run(paragraph, text: str, font: str = BODY_FONT, size: Pt = BODY_SIZE, bold: bool = False):
    run = paragraph.add_run(text)
    _set_font(run, font, size, bold)
    return run


def _add_field(paragraph, code: str, font: str = BODY_FONT, size: Pt | None = None) -> None:
    run = paragraph.add_run()
    _set_font(run, font, size)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = code
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(sep)
    run._r.append(end)


def _repeat_header(table) -> None:
    if not table.rows:
        return
    tr_pr = table.rows[0]._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)


def _cell_shade(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def _no_split(row) -> None:
    tr_pr = row._tr.get_or_add_trPr()
    cant = OxmlElement("w:cantSplit")
    tr_pr.append(cant)


def _table_borders(table, outer: str = "8", inner: str = "4") -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge, size in (("top", outer), ("left", outer), ("bottom", outer), ("right", outer),
                       ("insideH", inner), ("insideV", inner)):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), size)
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), "000000")
        borders.append(el)
    tbl_pr.append(borders)


def _merge_vertical(table, rows: list[list[str]]) -> None:
    """PDF 表里的纵向合并单元格会被抽成多行（下面几行前几列是空的），这里把空单元合并回上一格。"""
    cols = max((len(r) for r in rows), default=0)
    for j in range(cols):
        i = 2  # 表头不参与合并，否则"备注"这类表头会被拉到第一行数据格
        while i < len(rows):
            cell_text = rows[i][j] if j < len(rows[i]) else ""
            above = rows[i - 1][j] if j < len(rows[i - 1]) else ""
            row_has_text = any((c or "").strip() for c in rows[i])
            if not cell_text and above and row_has_text:
                k = i
                while k < len(rows) and not (rows[k][j] if j < len(rows[k]) else ""):
                    k += 1
                if k - 1 > i - 1:
                    table.cell(i - 1, j).merge(table.cell(k - 1, j))
                i = k
            else:
                i += 1


def _fit_columns(
    table, rows: list[list[str]], total_cm: float = 15.4, col_weights: list[float] | None = None
) -> None:
    """按各列最长内容分宽度，避免 Word 默认五等分把"序号"撑得和"约定内容"一样宽。

    ``col_weights`` 给定时直接当权重用：自查表这类"列数少但内容长短悬殊"的表，
    纯按字符数分宽度会把三字表头挤成竖排。
    """
    cols = max(len(r) for r in rows)
    if col_weights:
        weights = list(col_weights)[:cols]
        while len(weights) < cols:
            weights.append(1.0)
    else:
        longest = [0] * cols
        for row in rows:
            for j in range(cols):
                text = (row[j] if j < len(row) else "") or ""
                longest[j] = max(longest[j], min(len(text), 28))
        weights = [max(n, 3) + 3 for n in longest]
    total = sum(weights)
    widths = [max(1.2, total_cm * w / total) for w in weights]
    scale = total_cm / sum(widths)
    if scale < 1:
        widths = [w * scale for w in widths]

    table.autofit = False
    tbl_pr = table._tbl.tblPr
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tbl_pr.append(layout)
    for row in table.rows:
        for j, cell in enumerate(row.cells):
            cell.width = Cm(widths[j])
    # 只设 tcW 不设 tblGrid 的话，LibreOffice 会按等宽栅格排，表头和表体错位
    for j, column in enumerate(table.columns):
        column.width = Cm(widths[j])


def _add_table(doc: Document, rows: list[list[str]], col_weights: list[float] | None = None) -> None:
    if not rows:
        return
    cols = max(len(r) for r in rows)
    table = doc.add_table(rows=0, cols=cols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _table_borders(table)

    for i, row in enumerate(rows):
        cells = table.add_row().cells
        _no_split(table.rows[-1])
        for j in range(cols):
            text = _tidy(row[j]) if j < len(row) else ""
            cell = cells[j]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            para = cell.paragraphs[0]
            para.alignment = WD_ALIGN_PARAGRAPH.CENTER if i == 0 else WD_ALIGN_PARAGRAPH.LEFT
            fmt = para.paragraph_format
            fmt.space_before = Pt(2)
            fmt.space_after = Pt(2)
            fmt.line_spacing_rule = WD_LINE_SPACING.SINGLE
            fmt.first_line_indent = Pt(0)
            _run(para, text, BODY_FONT, TABLE_SIZE, bold=(i == 0))
            if i == 0:
                _cell_shade(cell, "F2F2F2")
    _fit_columns(table, rows, col_weights=col_weights)
    _merge_vertical(table, rows)
    _repeat_header(table)

    gap = doc.add_paragraph()
    gap.paragraph_format.space_before = Pt(0)
    gap.paragraph_format.space_after = Pt(6)


def _cn_number(n: int) -> str:
    if n <= 10:
        return _CN_DIGITS[n] if n < 10 else "十"
    if n < 20:
        return "十" + _CN_DIGITS[n % 10]
    dozens, ones = divmod(n, 10)
    return _CN_DIGITS[dozens] + "十" + (_CN_DIGITS[ones] if ones else "")


def _cn_date(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return iso
    year = "".join(_CN_DIGITS[int(c)] for c in str(d.year))
    return f"{year}年{_cn_number(d.month)}月{_cn_number(d.day)}日"


def _cover(doc: Document, meta: dict[str, str]) -> None:
    top = doc.add_paragraph()
    top.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    code = meta.get("project_code")
    if code:
        _run(top, f"项目编号：{code}", BODY_FONT, Pt(12))

    for _ in range(4):
        doc.add_paragraph()

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(6)
    _run(title, meta.get("project_name") or "【待填写：项目名称】", HEAD_FONT, Pt(22), bold=True)

    sub = doc.add_paragraph()
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub.paragraph_format.space_before = Pt(18)
    sub.paragraph_format.space_after = Pt(24)
    _run(sub, "投  标  文  件", HEAD_FONT, Pt(40), bold=True)

    rule = doc.add_paragraph()
    p_pr = rule._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "18")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "000000")
    p_bdr.append(bottom)
    p_pr.append(p_bdr)
    rule.paragraph_format.space_after = Pt(48)

    tenderer = meta.get("tenderer")
    if tenderer:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run(p, f"招 标 人：{tenderer}", BODY_FONT, Pt(14))

    for _ in range(4):
        doc.add_paragraph()

    for label, key in (("投 标 人", "bidder"), ("日　　期", "date")):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(12)
        value = meta.get(key) or ""
        if key == "date" and value:
            value = _cn_date(value)
        if not value:
            value = "＿" * 10
        _run(p, f"{label}：{value}", BODY_FONT, Pt(14))


def _toc(doc: Document, entries: list[tuple[int, str, int]] | None = None) -> None:
    head = doc.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head.paragraph_format.space_after = Pt(18)
    _run(head, "目　　录", HEAD_FONT, Pt(18), bold=True)

    if not entries:
        p = doc.add_paragraph()
        p.paragraph_format.line_spacing = 1.5
        _add_field(p, 'TOC \\o "1-2" \\h \\z \\u')
        return

    # 目录域 + 预置结果：Word 打开即可见，按 F9 还能重算页码
    first = doc.add_paragraph()
    first.paragraph_format.line_spacing = 1.5
    first.paragraph_format.space_after = Pt(0)
    run = first.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = 'TOC \\o "1-2" \\h \\z \\u'
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(sep)

    last = first
    for level, text, page in entries:
        p = doc.add_paragraph()
        fmt = p.paragraph_format
        fmt.line_spacing = 1.5
        fmt.space_after = Pt(0)
        fmt.tab_stops.add_tab_stop(Cm(15.4), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
        if level == 2:
            fmt.left_indent = Cm(0.74)
        _run(p, text, BODY_FONT, Pt(12))
        _run(p, "\t" + str(page), BODY_FONT, Pt(12))
        last = p

    end_run = last.add_run()
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    end_run._r.append(end)


def _page_number_paragraph(para) -> None:
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _run(para, "第 ", BODY_FONT, Pt(9))
    _add_field(para, "PAGE", BODY_FONT, Pt(9))
    _run(para, " 页  共 ", BODY_FONT, Pt(9))
    _add_field(para, "NUMPAGES", BODY_FONT, Pt(9))
    _run(para, " 页", BODY_FONT, Pt(9))


def _clear_part(part) -> None:
    """清掉页眉页脚里的内容，只留一个空段落（Word 要求至少一段）。"""
    paras = list(part.paragraphs)
    if not paras:
        paras = [part.add_paragraph()]
    for extra in paras[1:]:
        extra._element.getparent().remove(extra._element)
    first = paras[0]
    for run in list(first.runs):
        run._element.getparent().remove(run._element)


def _header_footer(section, meta: dict[str, str], label: str = "投标文件") -> None:
    header = section.header
    header.is_linked_to_previous = False
    _clear_part(header)
    para = header.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    name = meta.get("project_name") or ""
    _run(para, f"{name}　{label}" if name else label, BODY_FONT, Pt(9))
    p_pr = para._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "1")
    bottom.set(qn("w:color"), "808080")
    p_bdr.append(bottom)
    p_pr.append(p_bdr)

    footer = section.footer
    footer.is_linked_to_previous = False
    _clear_part(footer)
    _page_number_paragraph(footer.paragraphs[0])


def _template_header_footer(section, meta: dict[str, str]) -> None:
    """模板模式：页眉沿用模板（公司标识、logo），页脚统一换成页码。"""
    section.header.is_linked_to_previous = True
    footer = section.footer
    footer.is_linked_to_previous = False
    _clear_part(footer)
    _page_number_paragraph(footer.paragraphs[0])


def _page_setup(section) -> None:
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(3.0)
    section.right_margin = Cm(2.6)
    section.header_distance = Cm(1.5)
    section.footer_distance = Cm(1.5)


def _restart_numbering(section, start: int = 1) -> None:
    sect_pr = section._sectPr
    pg = OxmlElement("w:pgNumType")
    pg.set(qn("w:start"), str(start))
    sect_pr.append(pg)


def _update_fields_on_open(doc: Document) -> None:
    settings = doc.settings.element
    el = OxmlElement("w:updateFields")
    el.set(qn("w:val"), "true")
    settings.append(el)


def _heading_spec(chapter_no: int, title: str) -> tuple[int, str]:
    """保留招标文件原编号：一、/（一）/1-1 这类标题按原样落，其余才编"第X章"。"""
    title = title.strip()
    if _SUB_HEADING.match(title):
        return 2, title
    if _FORM_CODE.match(title) or "封面" in title:
        # 招标文件的格式编号（1-1、2-1-1）和封面本身带编号，再加"第X章"就重了
        return 1, title
    clean_text = re.sub(r"^[一二三四五六七八九十百]+[、.]\s*", "", title).strip() or title
    return 1, f"第{_cn_number(chapter_no)}章　{clean_text}"


_ITEM_START = re.compile(r"^(?:\d+[.、]|[（(][一二三四五六七八九十百\d]+[）)]|[一二三四五六七八九十百]+[、.]|注[：:]|说明[：:]|致[：:])")
_SENTENCE_END = "。！？；：】"
_TITLE_LINE = re.compile(r"^.{2,20}(?:书|函|表|文本|声明|格式|文件)$")


def _norm_title(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    text = _CHAPTER_PREFIX.sub("", text)
    text = _SUB_HEADING.sub("", text)
    text = _FORM_CODE.sub("", text)
    return text.strip("：:。 ")


def _join_lines(text: str, skip_titles: set[str] | None = None) -> list[str]:
    """PDF 的换行不等于段落：上一行没写完就接着并，避免正文一句一段地断在半截。

    照录章节的块里常把上级标题、本章标题也带进来，开头的这些行要丢掉。
    """
    skip = skip_titles or set()
    paragraphs: list[str] = []
    buffer = ""
    dropped = 0
    for raw in text.split("\n"):
        line = _tidy(raw)
        if not line:
            if buffer:
                paragraphs.append(buffer)
                buffer = ""
            continue
        if dropped < 3 and _norm_title(line) in skip:
            dropped += 1
            continue
        if buffer and (_ITEM_START.match(line) or _TITLE_LINE.match(line) or buffer[-1] in _SENTENCE_END
                       or (buffer.startswith("致：") and len(buffer) <= 20)
                       or _LABEL_LINE.match(line) or re.search(r"[。！？；：]$", buffer)):
            paragraphs.append(buffer)
            buffer = line
        elif not buffer:
            buffer = line
        else:
            buffer += line
    if buffer:
        paragraphs.append(buffer)
    return paragraphs


def _body(doc: Document, text: str, skip_titles: set[str] | None = None) -> None:
    stripped = text.strip()
    if re.fullmatch(r"（按招标文件格式填写[：:].*）", stripped):
        # 空格式章只有一句"按格式填写"的提示，居中弱化，不要当正文
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(12)
        p.paragraph_format.space_after = Pt(12)
        run = _run(p, stripped, BODY_FONT, Pt(10.5))
        run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
        return
    for line in _join_lines(text, skip_titles):
        if not line:
            continue
        p = doc.add_paragraph()
        fmt = p.paragraph_format
        fmt.first_line_indent = Pt(24)
        fmt.line_spacing = 1.5
        fmt.space_before = Pt(0)
        fmt.space_after = Pt(0)
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        _run(p, line)


def count_placeholders(section: dict) -> int:
    """统计一章的待填处：表格单元格里的也算，不能只看 body。"""
    blocks = section.get("blocks") or []
    if not blocks:
        return (section.get("body") or "").count(PLACEHOLDER)
    total = 0
    for block in blocks:
        if block.get("type") == "table":
            total += sum(cell.count(PLACEHOLDER) for row in block.get("rows", []) for cell in row)
        else:
            total += (block.get("text") or "").count(PLACEHOLDER)
    return total


def plan_headings(sections: list[dict]) -> list[tuple[int, str, dict]]:
    """定章节落成的标题级别与显示文字；目录和正文共用这一份计划。"""
    plan: list[tuple[int, str, dict]] = []
    chapter_no = 0
    # 招标文件本身用 1-1、2-1-1 这类格式号编排时，再加"第X章"会打架，整份按原编号走
    form_mode = any(_FORM_CODE.match(s["title"].strip()) for s in sections)
    for sec in sections:
        title = sec["title"].strip()
        if _SUB_HEADING.match(title):
            level, display = 2, title
        elif form_mode or _FORM_CODE.match(title) or "封面" in title:
            level, display = 1, title
        else:
            chapter_no += 1
            level, display = _heading_spec(chapter_no, title)
        plan.append((level, display, sec))
    return plan


def _default_styles(doc: Document) -> None:
    normal = doc.styles["Normal"]
    _set_font(normal, BODY_FONT, BODY_SIZE)

    h1 = doc.styles["Heading 1"]
    _set_font(h1, HEAD_FONT, Pt(16), bold=True)
    h1.font.color.rgb = RGBColor(0, 0, 0)
    h1.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    h1.paragraph_format.space_before = Pt(12)
    h1.paragraph_format.space_after = Pt(18)
    h1.paragraph_format.line_spacing = 1.5
    h1.paragraph_format.page_break_before = True
    h1.paragraph_format.keep_with_next = True

    h2 = doc.styles["Heading 2"]
    _set_font(h2, HEAD_FONT, Pt(14), bold=True)
    h2.font.color.rgb = RGBColor(0, 0, 0)
    h2.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.LEFT
    h2.paragraph_format.space_before = Pt(12)
    h2.paragraph_format.space_after = Pt(6)
    h2.paragraph_format.line_spacing = 1.5
    h2.paragraph_format.first_line_indent = Pt(0)
    h2.paragraph_format.keep_with_next = True


def _ensure_styles(doc: Document) -> None:
    """模板模式：字体字号交给模板，只保证 add_heading 需要的样式存在。"""
    for name in ("Normal", "Heading 1", "Heading 2"):
        try:
            doc.styles[name]
        except KeyError:
            doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)


def _blank_from_template(path: Path) -> Document:
    """打开模板，清掉正文，只留样式定义和最后一个 sectPr（纸张、页边距）。"""
    doc = Document(str(path))
    body = doc.element.body
    for child in list(body):
        if child.tag != qn("w:sectPr"):
            body.remove(child)
    return doc


def _scrub_properties(doc: Document, meta: dict[str, str]) -> None:
    """导出前清掉作者 / 最后修改人等文档属性，避免暗标场景带出身份信息。"""
    cp = doc.core_properties
    cp.author = ""
    cp.last_modified_by = ""
    cp.comments = ""
    cp.category = ""
    cp.keywords = ""
    cp.language = ""
    cp.subject = ""
    cp.title = meta.get("project_name") or ""
    try:
        cp.revision = 1
    except (AttributeError, TypeError, ValueError):
        pass


def export_docx(
    gen: dict,
    meta: dict[str, str],
    out_path: str | Path,
    toc_pages: list[int] | None = None,
    template: Path | None = None,
) -> Path:
    if template is not None:
        doc = _blank_from_template(Path(template))
        _ensure_styles(doc)
    else:
        doc = Document()
        _default_styles(doc)
    _scrub_properties(doc, meta)
    from_template = template is not None

    # 第 1 节：封面（无页脚页码；模板模式下页眉沿用模板）
    cover = doc.sections[0]
    if not from_template:
        _page_setup(cover)
    else:
        cover.footer.is_linked_to_previous = False
        _clear_part(cover.footer)
    _cover(doc, meta)

    # 第 2 节：目录 + 正文 + 附录，页码从 1 起
    body_section = doc.add_section(WD_SECTION.NEW_PAGE)
    if not from_template:
        _page_setup(body_section)
    _restart_numbering(body_section)
    if from_template:
        _template_header_footer(body_section, meta)
    else:
        _header_footer(body_section, meta)

    pending: list[tuple[str, int]] = []
    sections = gen.get("sections", [])
    title_keys = {_norm_title(s["title"]) for s in sections}
    plan = plan_headings(sections)
    entries = None
    if toc_pages:
        entries = [(level, display, page) for (level, display, _), page in zip(plan, toc_pages)]
    _toc(doc, entries)

    for level, display, sec in plan:
        doc.add_heading(display, level=level)
        blocks = sec.get("blocks") or ([{"type": "text", "text": sec.get("body", "")}] if sec.get("body") else [])
        has_table = any(b.get("type") == "table" for b in blocks)
        buffer: list[str] = []
        for block in blocks:
            if block.get("type") == "table":
                if buffer:
                    _body(doc, "\n".join(buffer), title_keys)
                    buffer = []
                _add_table(doc, block.get("rows", []))
            else:
                text = block.get("text") or ""
                if has_table and re.fullmatch(r"\s*（按招标文件格式填写[：:].*）\s*", text):
                    # 章节里已有实际内容（表格）时，这句"按格式填写"的提示就多余了
                    continue
                buffer.append(text)
        if buffer:
            _body(doc, "\n".join(buffer), title_keys)
        count = count_placeholders(sec)
        if count:
            pending.append((display, count))

    if pending:
        appendix = doc.add_heading("附　待填清单", level=1)
        appendix.style = doc.styles["Heading 1"]
        intro = doc.add_paragraph()
        intro.paragraph_format.space_after = Pt(12)
        _run(intro, "以下章节仍有【待填写】占位，提交前请逐项补齐。", BODY_FONT, BODY_SIZE)
        rows = [["序号", "章节", "待填处数"]] + [
            [str(i), title, str(count)] for i, (title, count) in enumerate(pending, start=1)
        ]
        _add_table(doc, rows)

    _update_fields_on_open(doc)
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def verify_docx(path: str | Path, gen: dict) -> dict[str, int | bool]:
    """回读校验：段落/表格数量和生成结果对得上，且没有空文档。"""
    doc = Document(str(path))
    expect_tables = sum(
        1 for s in gen.get("sections", []) for b in (s.get("blocks") or []) if b.get("type") == "table"
    )
    headings = [p for p in doc.paragraphs if p.style.name.startswith("Heading")]
    body_headings = [p for p in headings if not p.text.startswith("附")]
    return {
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
        "tables_expected": expect_tables,
        "headings": len(headings),
        "sections_expected": len(gen.get("sections", [])),
        "placeholders": sum(count_placeholders(s) for s in gen.get("sections", [])),
        "ok": len(doc.tables) >= expect_tables and len(body_headings) >= len(gen.get("sections", [])),
    }



