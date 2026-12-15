"""把一份已存在的标书 docx 读成章节树，供 24 条规则复用。

边界：只认文本与章节结构，不还原版式、不读批注、不解析图片。判断依据是
Word 标题样式（Heading N／标题 N）；整份没有标题样式时才退回“编号行”启发式
（“第一章 …”，全文出现 3 次以上就只按它切，“一、”“1.” 归正文）。
两条都不成立就整份算一章——规则里凡依赖章节的会判 unverifiable，不硬猜。
"""

from __future__ import annotations

import re
from io import BytesIO

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pydantic import BaseModel, Field

_HEADING_STYLE = re.compile(r"^(Heading|标题)\s*(\d+)$", re.IGNORECASE)
# 兜底：“第一章 …”“一、……”“1.2 ……”，且整行不长于 60 字
_NUMBERED_TITLE = re.compile(
    r"^\s*(第[一二三四五六七八九十百]+[章节部分]|[一二三四五六七八九十]+[、.．]|\d+(?:\.\d+){0,3}[、.\s])"
)
# 只认“第X章/第X部分”作章级标题：“一、”“1.” 在正文里太常见（列表、承诺条款），
# 用它们切章会把一份 19 章的标书炸成 46 章，还连带假报 R20。
_CHAPTER_TITLE = re.compile(r"^\s*第[一二三四五六七八九十百]+(?:章|部分)")
FIRST_SECTION_TITLE = "封面及未编号内容"


class DocxSection(BaseModel):
    seq: int
    level: int = 1
    title: str
    body: str = ""


class DocxDoc(BaseModel):
    sections: list[DocxSection] = Field(default_factory=list)
    paragraphs: int = 0
    tables: int = 0
    chars: int = 0
    by_style: bool = False  # 章节靠标题样式切出来的？否则是编号行兜底

    @property
    def words(self) -> int:
        return sum(len(s.body) for s in self.sections)


def _heading_level(par: Paragraph) -> int | None:
    name = (par.style.name or "").strip()
    m = _HEADING_STYLE.match(name)
    if m:
        return max(1, int(m.group(2)))
    return None


def _looks_like_title(text: str) -> bool:
    if not text or len(text) > 60:
        return False
    return bool(_NUMBERED_TITLE.match(text))


def _looks_like_chapter(text: str) -> bool:
    if not text or len(text) > 60:
        return False
    return bool(_CHAPTER_TITLE.match(text))


def _split_by_numbering(lines: list[str]) -> list[DocxSection]:
    # 全文有 3 个以上“第X章/第X部分”时，说明作者确实按章组织，就只按它切；
    # 否则维持原来的宽口径（“一、”“1.” 也算），免得整份只有一层小标题时一章都切不出来。
    chapter_only = sum(1 for line in lines if _looks_like_chapter(line)) >= 3
    sections: list[DocxSection] = []
    for line in lines:
        is_title = _looks_like_chapter(line) if chapter_only else _looks_like_title(line)
        if is_title:
            sections.append(DocxSection(seq=len(sections) + 1, level=1, title=line.strip()))
        elif sections:
            sections[-1].body += ("" if not sections[-1].body else "\n") + line
        else:
            sections.append(DocxSection(seq=1, level=1, title=FIRST_SECTION_TITLE))
            sections[0].body += ("" if not sections[0].body else "\n") + line
    return sections


def read_docx(data: bytes) -> DocxDoc:
    doc = Document(BytesIO(data))
    sections: list[DocxSection] = []
    current: DocxSection | None = None
    paras = 0
    tables = 0
    chars = 0
    style_headings = 0
    all_lines: list[str] = []

    def push(title: str, level: int) -> None:
        nonlocal current
        current = DocxSection(seq=len(sections) + 1, level=level, title=title.strip())
        sections.append(current)

    def append(text: str) -> None:
        nonlocal current
        if not text:
            return
        if current is None:
            push(FIRST_SECTION_TITLE, 1)
        assert current is not None
        current.body += ("" if not current.body else "\n") + text

    for element in doc.element.body.iterchildren():
        tag = element.tag.split("}")[-1]
        if tag == "p":
            par = Paragraph(element, doc)
            text = (par.text or "").strip()
            paras += 1
            chars += len(text)
            if not text:
                continue
            all_lines.append(text)
            level = _heading_level(par)
            if level is not None:
                style_headings += 1
                push(text, level)
            else:
                append(text)
        elif tag == "tbl":
            table = Table(element, doc)
            tables += 1
            rows = []
            for row in table.rows:
                cells = [(c.text or "").strip().replace("\n", " ") for c in row.cells]
                if any(cells):
                    rows.append(" | ".join(cells))
            block = "\n".join(rows)
            chars += len(block)
            append(block)

    if style_headings == 0 and all_lines:
        # 没有标题样式：整份按“第一章／一、／1.2”这类编号行重切一遍
        return DocxDoc(
            sections=_split_by_numbering(all_lines),
            paragraphs=paras,
            tables=tables,
            chars=chars,
            by_style=False,
        )

    return DocxDoc(
        sections=sections, paragraphs=paras, tables=tables, chars=chars, by_style=True
    )