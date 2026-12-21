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

from app.config import get_settings
from app.services import fill_images
from app.services.placeholders import count_tokens

BODY_FONT = "宋体"
HEAD_FONT = "黑体"
BODY_SIZE = Pt(12)
TABLE_SIZE = Pt(10.5)
PLACEHOLDER = "【待填写】"

_CHAPTER_PREFIX = re.compile(
    r"^(?:第[一二三四五六七八九十百]+[章节]\s*|[（(][一二三四五六七八九十百]+[）)]\s*|[一二三四五六七八九十百]+[、.]\s*|\d+[、.]\s*)"
)
_BARE_NUMBER = re.compile(r"^\d{1,2}(?=[\u4e00-\u9fff（(])")
_SUB_HEADING = re.compile(r"^[（(][一二三四五六七八九十百\d]+[）)]")
_FORM_CODE = re.compile(r"^\d+(?:-\d+)+\s*")
_CN_DIGITS = "〇一二三四五六七八九"
_HINT_ONLY = re.compile(r"^（按招标文件格式填写[：:].*）$")
_DATE_LINE = re.compile(r"^(?:日期[：:]?\s*)?\d{4}年\d{1,2}月\d{1,2}日$")
_SIGN_LINE = re.compile(
    r"(?:投标人(?:名称)?|供应商(?:名称)?|单位名称|公司(?:（单位）)?名称|"
    r"法定代表人(?:（单位负责人）)?|委托代理人|授权代表|日期)"
    r"[^\n]{0,14}[：:][^\n]{0,40}$"
)
_ATTACH_LINE = re.compile(r"^(?:附件\s*\d*|附[：:]|说明[：:]|注[：:]|备注[：:])")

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


def _append_fill_image(paragraph, filename: str, fill_images_dir: Path | str | None):
    """把一个签章图片标记落成真正的内嵌图片；文件缺失/损坏时返回 None。"""
    path = fill_images.resolve_in(fill_images_dir, filename)
    if path is None:
        return None
    try:
        height_cm = 2.0
        try:
            from docx.image.image import Image as DocxImage

            info = DocxImage.from_file(str(path))
            if info.px_width and info.px_height:
                ratio = float(info.px_width) / float(info.px_height)
                if ratio > 0 and ratio * height_cm > 4.5:
                    height_cm = 4.5 / ratio
        except Exception:  # noqa: BLE001 - 图片尺寸读不到时退回固定高度
            pass
        run = paragraph.add_run(" ")
        run.add_picture(str(path), height=Cm(height_cm))
        return run
    except Exception:  # noqa: BLE001 - 单个坏图不应让整份导出失败
        return None


def _run_with_images(
    paragraph,
    text: str,
    fill_images_dir: Path | str | None = None,
    font: str = BODY_FONT,
    size: Pt = BODY_SIZE,
    bold: bool = False,
):
    if not fill_images_dir or not fill_images.has_marker(text):
        return [_run(paragraph, text, font, size, bold)]
    runs = []
    for is_image, chunk in fill_images.split_markers(text):
        if not is_image:
            if chunk:
                runs.append(_run(paragraph, chunk, font, size, bold))
            continue
        run = _append_fill_image(paragraph, chunk, fill_images_dir)
        if run is None:
            runs.append(_run(paragraph, "【签章图片缺失】", font, size, bold))
        else:
            runs.append(run)
    return runs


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


def _add_table(
    doc: Document,
    rows: list[list[str]],
    col_weights: list[float] | None = None,
    *,
    merge_vertical: bool = False,
    fill_images_dir: Path | str | None = None,
) -> None:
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
            _run_with_images(para, text, fill_images_dir, BODY_FONT, TABLE_SIZE, bold=(i == 0))
            if i == 0:
                _cell_shade(cell, "F2F2F2")
    _fit_columns(table, rows, col_weights=col_weights)
    if merge_vertical:
        # 仅 PDF 原文照录表需要把抽取产生的纵向空单元合并；模板/生成表里的空单元必须保持空白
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


def _cover(doc: Document, meta: dict[str, object]) -> None:
    top = doc.add_paragraph()
    top.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    code = str(meta.get("project_code") or "")
    if code:
        _run(top, f"项目编号：{code}", BODY_FONT, Pt(12))

    for _ in range(4):
        doc.add_paragraph()

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.space_after = Pt(6)
    _run(title, str(meta.get("project_name") or "【待填写：项目名称】"), HEAD_FONT, Pt(22), bold=True)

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

    tenderer = str(meta.get("tenderer") or "")
    if tenderer:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        _run(p, f"招 标 人：{tenderer}", BODY_FONT, Pt(14))

    for _ in range(4):
        doc.add_paragraph()

    # 暗标封面只留日期，不能印投标人公司名（会命中暗标自检的公司名风险项）
    cover_lines: list[tuple[str, str]] = [("日　　期", "date")]
    if str(meta.get("bid_mode") or "") != "dark":
        cover_lines.insert(0, ("投 标 人", "bidder"))
    for label, key in cover_lines:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(12)
        value = str(meta.get(key) or "")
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


def _header_footer(section, meta: dict[str, object], label: str = "投标文件") -> None:
    header = section.header
    header.is_linked_to_previous = False
    _clear_part(header)
    para = header.paragraphs[0]
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    name = str(meta.get("project_name") or "")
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


def _template_header_footer(section, meta: dict[str, object]) -> None:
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
    raw = title.strip()
    if _SUB_HEADING.match(raw):
        return 2, raw
    if _FORM_CODE.match(raw) or "封面" in raw:
        # 招标文件的格式编号（1-1、2-1-1）和封面本身带编号，再加"第X章"就重了
        return 1, raw
    # PDF 里常见“2授权委托书”这种裸数字前缀，先去掉，避免“第二章 2授权委托书”
    title = _BARE_NUMBER.sub("", raw).strip() or raw
    if _SUB_HEADING.match(title):
        return 2, title
    clean_text = re.sub(r"^[一二三四五六七八九十百]+[、.]\s*", "", title).strip() or title
    return 1, f"第{_cn_number(chapter_no)}章　{clean_text}"


_ITEM_START = re.compile(r"^(?:\d+[.、]|[（(][一二三四五六七八九十百\d]+[）)]|[一二三四五六七八九十百]+[、.]|注[：:]|说明[：:]|致[：:])")
_SENTENCE_END = "。！？；：】"
_TITLE_LINE = re.compile(r"^.{2,20}(?:书|函|表|文本|声明|格式|文件)$")


def _norm_title(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    text = _CHAPTER_PREFIX.sub("", text)
    text = _BARE_NUMBER.sub("", text)
    text = _SUB_HEADING.sub("", text)
    text = _FORM_CODE.sub("", text)
    return text.strip("：:。 ")


def _is_title_line(line: str, skip_titles: set[str] | None) -> bool:
    skip = skip_titles or set()
    norm = _norm_title(line)
    if not norm:
        return False
    if norm in skip:
        return True
    # 上级标题 / 本章标题在 PDF 断行里可能多出编号或格式后缀；只有长度接近时才当标题，
    # 避免正文里引用到其他章节标题（如《投标人资格声明书》）被误删。
    return len(norm) >= 4 and any(
        len(k) >= 4 and (k in norm or norm in k) and len(norm) <= len(k) + 10 for k in skip
    )


def _is_standalone(line: str) -> bool:
    """签名、日期、附件、说明和纯标签行必须独占一段，不能被并进上一句。"""
    line = line.strip()
    if not line:
        return False
    if fill_images.has_marker(line):
        return True
    if _ATTACH_LINE.match(line) or _DATE_LINE.match(line):
        return True
    if _LABEL_LINE.match(line):
        return True
    if line.endswith(("（盖章）", "（签字）", "（签字或签章）", "（公章）")):
        return True
    if _SIGN_LINE.match(line) and (
        any(hint in line for hint in ("签字", "签章", "盖章", "公章", "日期"))
        or line.endswith(("：", ":"))
        or len(line) <= 30
    ):
        return True
    return False


def _join_lines(text: str, skip_titles: set[str] | None = None) -> list[str]:
    """PDF 的换行不等于段落：上一行没写完就接着并，避免正文一句一段地断在半截。

    照录章节的块里常把上级标题、本章标题也带进来，开头的这些行要丢掉；
    签名/日期/附件/说明行单独成段，绝不并入正文。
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
        if dropped < 5 and _is_title_line(line, skip):
            dropped += 1
            continue
        if _is_standalone(line):
            if buffer:
                paragraphs.append(buffer)
                buffer = ""
            paragraphs.append(line)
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


def _stamp_targets(line: str, available: set[str]) -> set[str]:
    text = line.strip()
    if not text or len(text) > 60:
        return set()
    # 只认“标签（盖章/签字）：值”形式的落款行；正文句子里提到“签字”不能盖章
    if "：" in text:
        label = text.split("：", 1)[0]
    elif ":" in text:
        label = text.split(":", 1)[0]
    else:
        return set()
    has_sign = any(hint in label for hint in ("签字", "签章", "盖章", "公章")) or any(
        mark in line for mark in ("（电子签章）", "（电子印章）", "（单位电子印章）", "（电子公章）")
    )
    if not has_sign:
        return set()
    has_legal = "法定代表人" in line
    has_auth = any(k in line for k in ("委托代理人", "授权代表"))
    if has_legal and has_auth:
        # “法定代表人或授权代表（签字）”这种合并落款只盖一个，优先用授权代表签字
        if "authorized_sign" in available:
            return {"authorized_sign"}
        return {"legal_rep_seal"} if "legal_rep_seal" in available else set()
    if has_legal:
        return {"legal_rep_seal"}
    if has_auth:
        return {"authorized_sign"}
    if any(k in line for k in ("投标人", "供应商", "单位名称", "公司（单位）名称", "公司名称", "企业名称")):
        return {"company_seal"}
    return set()


def _append_stamps(paragraph, line: str, stamps: list[dict] | None) -> None:
    if not stamps or fill_images.has_marker(line):
        # 这一行已经由用户在待填清单里贴了签章图片，不再重复盖自动印章
        return
    available = {str(s.get("kind") or "") for s in stamps}
    targets = _stamp_targets(line, available)
    if not targets:
        return
    for stamp in stamps:
        kind = str(stamp.get("kind") or "")
        path = Path(str(stamp.get("path") or ""))
        if kind not in targets or not path.is_file():
            continue
        try:
            height = Cm(float(stamp.get("height_cm") or 2.0))
        except (TypeError, ValueError):
            height = Cm(2.0)
        try:
            run = paragraph.add_run(" ")
            run.add_picture(str(path), height=height)
        except Exception:  # noqa: BLE001 - 单个坏图不应让整份导出失败
            continue


def _clean_stamp_placeholders(line: str, stamps: list[dict] | None) -> str:
    """已经贴了印章/签字的落款行，去掉占位符文字，避免“章在图上方、文字还写待填写”。"""
    if not stamps or fill_images.has_marker(line):
        return line
    available = {str(s.get("kind") or "") for s in stamps}
    if not _stamp_targets(line, available):
        return line
    cleaned = re.sub(r"【待填写[^】]*】", "", line)
    cleaned = re.sub(r"[_＿]{2,}", "", cleaned)
    cleaned = re.sub(r"[（(](?:电子签章|电子印章|单位电子印章|电子公章)[）)]", "", cleaned)
    cleaned = re.sub(r"\s+$", "", cleaned)
    return cleaned or line


def _template_normal_font(doc: Document) -> tuple[str, Pt]:
    """模板模式：正文跟随模板的 Normal 样式（未设置时退回内置宋体小四）。"""
    try:
        style = doc.styles["Normal"]
        name = style.font.name or ""
        if not name:
            rpr = style.element.rPr
            if rpr is not None and rpr.rFonts is not None:
                name = rpr.rFonts.get(qn("w:eastAsia")) or rpr.rFonts.get(qn("w:ascii")) or ""
        size = style.font.size or BODY_SIZE
        return name or BODY_FONT, size
    except Exception:  # noqa: BLE001
        return BODY_FONT, BODY_SIZE


def _add_body_paragraph(
    doc: Document,
    line: str,
    stamps: list[dict] | None = None,
    body_font: str = BODY_FONT,
    body_size: Pt = BODY_SIZE,
    fill_images_dir: Path | str | None = None,
) -> None:
    if not line:
        return
    line = _clean_stamp_placeholders(line, stamps)
    p = doc.add_paragraph()
    fmt = p.paragraph_format
    standalone = _is_standalone(line)
    fmt.first_line_indent = Pt(0) if standalone else Pt(24)
    fmt.line_spacing = 1.5
    fmt.space_before = Pt(0)
    fmt.space_after = Pt(0)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT if standalone else WD_ALIGN_PARAGRAPH.JUSTIFY
    _run_with_images(p, line, fill_images_dir, body_font, body_size)
    _append_stamps(p, line, stamps)


def _body(
    doc: Document,
    text: str,
    skip_titles: set[str] | None = None,
    stamps: list[dict] | None = None,
    body_font: str = BODY_FONT,
    body_size: Pt = BODY_SIZE,
    fill_images_dir: Path | str | None = None,
) -> None:
    stripped = text.strip()
    if _HINT_ONLY.fullmatch(stripped):
        # 空格式章只有一句"按格式填写"的提示，居中弱化，不要当正文
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(12)
        p.paragraph_format.space_after = Pt(12)
        run = _run(p, stripped, BODY_FONT, Pt(10.5))
        run.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
        return
    for line in _join_lines(text, skip_titles):
        _add_body_paragraph(doc, line, stamps, body_font, body_size, fill_images_dir=fill_images_dir)


def count_placeholders(section: dict) -> int:
    """统计一章的待填处：与待填清单共用同一套识别，表格单元格里的也算。"""
    patterns = get_settings().placeholder_patterns
    blocks = section.get("blocks") or []
    if not blocks:
        return count_tokens(str(section.get("body") or ""), patterns)
    total = 0
    for block in blocks:
        if block.get("type") == "table":
            total += sum(
                count_tokens(str(cell or ""), patterns)
                for row in block.get("rows", [])
                for cell in row
            )
        else:
            total += count_tokens(str(block.get("text") or ""), patterns)
    return total


def _section_has_content(section: dict) -> bool:
    blocks = section.get("blocks") or []
    if not blocks:
        body = str(section.get("body") or "").strip()
        return bool(body) and not bool(_HINT_ONLY.fullmatch(body))
    for block in blocks:
        if block.get("type") == "table":
            if any(
                str(cell or "").strip()
                for row in (block.get("rows") or [])
                for cell in row
            ):
                return True
        else:
            text = str(block.get("text") or "").strip()
            if text and not _HINT_ONLY.fullmatch(text):
                return True
    return False


def visible_sections(sections: list[dict]) -> list[dict]:
    """过滤掉只有标题（或只有“按格式填写”提示）的空容器章，避免导出空白页。"""
    return [sec for sec in sections if _section_has_content(sec)]


def plan_headings(sections: list[dict]) -> list[tuple[int, str, dict]]:
    """定章节落成的标题级别与显示文字；目录和正文共用这一份计划。"""
    sections = visible_sections(sections)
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
            clean = _BARE_NUMBER.sub("", title).strip() or title
            level, display = _heading_spec(chapter_no, clean)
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


def _scrub_properties(doc: Document, meta: dict[str, object]) -> None:
    """导出前清掉作者 / 最后修改人等文档属性，避免暗标场景带出身份信息。"""
    cp = doc.core_properties
    cp.author = ""
    cp.last_modified_by = ""
    cp.comments = ""
    cp.category = ""
    cp.keywords = ""
    cp.language = ""
    cp.subject = ""
    cp.title = str(meta.get("project_name") or "")
    try:
        cp.revision = 1
    except (AttributeError, TypeError, ValueError):
        pass


def _section_kind(title: str) -> str:
    text = re.sub(r"\s+", "", title)
    if any(
        k in text
        for k in (
            "开标一览表",
            "唱标一览表",
            "报价一览表",
            "分项报价表",
            "报价明细",
            "投标报价表",
            "投标价格明细表",
            "报价组成一览表",
        )
    ) or ("一览表" in text and any(k in text for k in ("开标", "唱标", "报价"))):
        return "quote"
    if any(k in text for k in ("业绩", "类似项目")):
        return "performance"
    if any(k in text for k in ("人员配备", "项目班子", "团队配备", "拟投入人员", "人员一览表", "人员表")):
        return "personnel"
    return ""


def _is_legacy_summary_table(rows: list[list[str]]) -> bool:
    """旧模板分支生成的“项目 | 内容”项目汇总表，信息量低且每章重复。"""
    if not rows or len(rows[0]) != 2:
        return False
    head = [_tidy(str(c or "")).replace(" ", "") for c in rows[0][:2]]
    return head[0] in ("项目", "项目名称", "名称") and head[1] in (
        "内容",
        "填写内容",
        "说明",
        "信息",
        "详情",
    )


def _is_real_special_table(rows: list[list[str]], kind: str) -> bool:
    if not rows:
        return False
    if kind == "quote":
        joined = "".join(str(c or "") for row in rows for c in row)
        header = "".join(str(c or "") for c in rows[0]) if rows else ""
        if "投标总报价" in joined:
            return True
        return "金额" in header and any(k in header for k in ("费用项目", "报价项", "报价"))
    markers = {
        "performance": ("合同金额", "完成时间"),
        "personnel": ("姓名", "岗位"),
    }.get(kind, ())
    if not markers:
        return False
    joined = "".join(str(c or "") for c in rows[0])
    return all(m in joined for m in markers)


def _has_real_table(blocks: list[dict], kind: str) -> bool:
    return any(
        block.get("type") == "table" and _is_real_special_table(block.get("rows") or [], kind)
        for block in blocks
    )


def _split_quote_item(item: str) -> tuple[str, str]:
    m = re.match(r"^(.*?)[\s：:]+([0-9][0-9,.]*\s*(?:万元|元)?)$", item.strip())
    if m:
        return m.group(1).strip(), m.group(2).replace(" ", "")
    return item.strip(), ""


def _special_rows(kind: str, meta: dict[str, object]) -> list[list[str]]:
    if kind == "quote":
        from app.rules._text import parse_money

        quote = meta.get("quote")
        quote = quote if isinstance(quote, dict) else {}
        total = str(quote.get("total") or "").strip()
        items = [str(x).strip() for x in (quote.get("items") or []) if str(x).strip()]
        if not total and not items:
            return []
        total_money = parse_money(total)
        total_cell = f"{total_money:,.2f}" if total_money is not None else total
        if not items:
            return [["项目", "金额"], ["投标总报价", total_cell]]
        rows = [["序号", "报价项", "金额"]]
        for i, item in enumerate(items, start=1):
            name, amount = _split_quote_item(item)
            money = parse_money(amount) if amount else None
            rows.append([str(i), name, f"{money:,.2f}" if money is not None else amount])
        if total:
            rows.append(["合计", "", total_cell])
        return rows

    materials = meta.get("materials")
    materials = materials if isinstance(materials, dict) else {}
    if kind == "performance":
        items = [x for x in (materials.get("performances") or []) if isinstance(x, dict)]
        if not items:
            return []
        rows = [["序号", "项目名称", "合同金额", "完成时间", "证明材料"]]
        for i, item in enumerate(items, start=1):
            rows.append(
                [
                    str(i),
                    str(item.get("name") or ""),
                    str(item.get("amount") or ""),
                    str(item.get("completed_at") or ""),
                    str(item.get("proof") or ""),
                ]
            )
        return rows
    if kind == "personnel":
        items = [x for x in (materials.get("personnel") or []) if isinstance(x, dict)]
        if not items:
            return []
        rows = [["序号", "姓名", "拟任岗位", "证书编号", "证书有效期"]]
        for i, item in enumerate(items, start=1):
            rows.append(
                [
                    str(i),
                    str(item.get("name") or ""),
                    str(item.get("role") or ""),
                    str(item.get("cert_no") or ""),
                    str(item.get("cert_expiry") or ""),
                ]
            )
        return rows
    return []


def export_docx(
    gen: dict,
    meta: dict[str, object],
    out_path: str | Path,
    toc_pages: list[int] | None = None,
    template: Path | None = None,
    include_pending: bool = True,
    include_toc: bool = True,
) -> Path:
    if template is not None:
        doc = _blank_from_template(Path(template))
        _ensure_styles(doc)
    else:
        doc = Document()
        _default_styles(doc)
    _scrub_properties(doc, meta)
    from_template = template is not None
    body_font, body_size = _template_normal_font(doc) if from_template else (BODY_FONT, BODY_SIZE)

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
    sections = visible_sections(gen.get("sections", []))
    title_keys = {_norm_title(s["title"]) for s in sections}
    plan = plan_headings(sections)
    raw_stamps = meta.get("stamps")
    raw_stamps = [s for s in raw_stamps if isinstance(s, dict)] if isinstance(raw_stamps, list) else []
    # 暗标不得出现投标人名称、徽标或电子印章，导出时不自动嵌任何签章图片
    stamps = [] if str(meta.get("bid_mode") or "") == "dark" else raw_stamps
    fill_images_dir = Path(str(meta.get("fill_images_dir"))) if meta.get("fill_images_dir") else None
    entries = None
    if toc_pages:
        entries = [(level, display, page) for (level, display, _), page in zip(plan, toc_pages)]
    if include_toc:
        _toc(doc, entries)

    for level, display, sec in plan:
        doc.add_heading(display, level=level)
        blocks = sec.get("blocks") or ([{"type": "text", "text": sec.get("body", "")}] if sec.get("body") else [])
        quoted = sec.get("strategy") == "quoted"
        special_kind = _section_kind(sec.get("title", ""))
        special_rows = _special_rows(special_kind, meta) if special_kind else []
        has_special_existing = bool(special_kind and _has_real_table(blocks, special_kind))
        other_text = any(
            b.get("type") != "table"
            and _tidy(str(b.get("text") or ""))
            and not _HINT_ONLY.fullmatch(_tidy(str(b.get("text") or "")))
            and not _is_standalone(_tidy(str(b.get("text") or "")))
            for b in blocks
        )
        buffer: list[str] = []

        def flush_buffer() -> None:
            nonlocal buffer
            if buffer:
                _body(doc, "\n".join(buffer), title_keys, stamps, body_font, body_size, fill_images_dir=fill_images_dir)
                buffer = []

        for block in blocks:
            if block.get("type") == "table":
                flush_buffer()
                rows = block.get("rows") or []
                if not rows:
                    continue
                if (
                    sec.get("strategy") == "template"
                    and _is_legacy_summary_table(rows)
                    and (special_rows or other_text)
                    and not _is_real_special_table(rows, special_kind)
                ):
                    continue
                _add_table(
                    doc,
                    rows,
                    merge_vertical=(sec.get("strategy") == "quoted"),
                    fill_images_dir=fill_images_dir,
                )
            else:
                text = str(block.get("text") or "")
                if _HINT_ONLY.fullmatch(text.strip()):
                    # 导出正文不需要保留“按格式填写”的提示；空容器章已在 visible_sections 过滤
                    continue
                if quoted:
                    buffer.append(text)
                else:
                    for raw_line in text.split("\n"):
                        line = _tidy(raw_line)
                        if not line or _is_title_line(line, title_keys):
                            continue
                        _add_body_paragraph(doc, line, stamps, body_font, body_size, fill_images_dir=fill_images_dir)
        flush_buffer()
        if (
            special_rows
            and not has_special_existing
            and (special_kind != "performance" or sec.get("strategy") == "template")
        ):
            _add_table(doc, special_rows)
        count = count_placeholders(sec)
        if count:
            pending.append((display, count))

    if pending and include_pending:
        appendix = doc.add_heading("附　待填清单", level=1)
        appendix.style = doc.styles["Heading 1"]
        intro = doc.add_paragraph()
        intro.paragraph_format.space_after = Pt(12)
        _run(intro, "以下章节仍有待填占位，提交前请逐项补齐。", BODY_FONT, BODY_SIZE)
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
    sections = visible_sections(gen.get("sections", []))
    expect_tables = sum(
        1 for s in sections for b in (s.get("blocks") or []) if b.get("type") == "table"
    )
    headings = [p for p in doc.paragraphs if p.style.name.startswith("Heading")]
    body_headings = [p for p in headings if not p.text.startswith("附")]
    return {
        "paragraphs": len(doc.paragraphs),
        "tables": len(doc.tables),
        "tables_expected": expect_tables,
        "headings": len(headings),
        "sections_expected": len(sections),
        "placeholders": sum(count_placeholders(s) for s in sections),
        "ok": len(doc.tables) >= expect_tables and len(body_headings) >= len(sections),
    }



