"""暗标元数据自检 + 文档内部重复段落检查。

这是独立于 24 条合规规则的检查包：不占用 R01–R24 编号，也不拦截导出。
只在本地读取 docx 的 zip 结构与 XML，不调用模型、不把内容发到第三方。

覆盖项：
- 文档属性：作者 / 最后修改人 / 文档内记录的公司与管理者；
- 正文、封面：是否出现投标人公司名；
- 页眉页脚：公司名与图片（可能是 Logo）；
- 隐藏文字（``w:vanish``）、白色字体；
- 批注（``comments.xml``）、修订痕迹（插入 / 删除 / 属性变更）；
- 文档内部完全重复与高相似段落（只查同一份文档，不做外部查重）。
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, OrderedDict
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any

from docx import Document
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.rules._text import squash

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"
_PIC_NS = "http://schemas.openxmlformats.org/drawingml/2006/picture"
_HEADING_STYLE = re.compile(r"^(Heading|标题)\s*(\d+)$", re.IGNORECASE)
_CHAPTER_TITLE = re.compile(r"^\s*第[一二三四五六七八九十百]+(?:章|部分)")
_HEADER_FOOTER_RE = re.compile(r"^word/(header|footer)\d*\.xml$")
_REVISION_TAGS = {
    "ins": "插入",
    "del": "删除",
    "moveFrom": "移出",
    "moveTo": "移入",
    "rPrChange": "字体属性变更",
    "pPrChange": "段落属性变更",
    "tblPrChange": "表格属性变更",
    "trPrChange": "行属性变更",
    "tcPrChange": "单元格属性变更",
    "sectPrChange": "节属性变更",
}
_DUP_MIN_CHARS = 40
_DUP_MAX_PARAGRAPHS = 700
_DUP_SIMILARITY = 0.72
_DUP_MAX_GROUPS = 20

_DARK_PATTERNS = (
    re.compile(r"暗标"),
    re.compile(r"匿名(?:投标|评审|密封|处理|递交)"),
    re.compile(r"不得[^。；\n]{0,12}(?:出现|体现|显示|暴露|泄露)[^。；\n]{0,12}(?:投标人名称|投标人|公司名称|单位名称)"),
)
_TEMPLATE_HINTS = (
    "该章为证照/证明材料类章节",
    "请插入真实有效",
    "请根据实际情况填写",
    "本页为格式",
    "格式模板",
)
_STATUTORY_HINTS = (
    "郑重声明",
    "财库",
    "财政部",
    "残疾人就业政府采购",
)
_CHAPTER_REF = re.compile(r"第\s*\d+\s*章《([^》]+)》")
_CN_CHAPTER_PREFIX = re.compile(r"^第[一二三四五六七八九十百0-9]+[章节部分]+[\s　]*")
_MODE_VALUES = {"auto", "open", "dark"}

# 内部重复检测去掉空白与常见标点后比较，不改动原始展示文本。
_DUP_PUNCT = re.compile(r"[\s　，。,.；;：:、！!？?（）()【】\[\]\"'“”‘’《》<>—\-_~·]")


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _read_props(zf: zipfile.ZipFile) -> tuple[dict[str, str], dict[str, str]]:
    core: dict[str, str] = {}
    app: dict[str, str] = {}
    names = set(zf.namelist())
    if "docProps/core.xml" in names:
        try:
            root = ET.fromstring(zf.read("docProps/core.xml"))
        except ET.ParseError:
            root = None
        if root is not None:
            keep = {
                "creator": "author",
                "lastModifiedBy": "last_modified_by",
                "title": "title",
                "subject": "subject",
                "description": "comments",
                "keywords": "keywords",
                "category": "category",
                "language": "language",
                "revision": "revision",
                "created": "created",
                "modified": "modified",
                "lastPrinted": "last_printed",
            }
            for el in root:
                key = keep.get(_local(el.tag))
                text = (el.text or "").strip()
                if key and text:
                    core[key] = text
    if "docProps/app.xml" in names:
        try:
            root = ET.fromstring(zf.read("docProps/app.xml"))
        except ET.ParseError:
            root = None
        if root is not None:
            keep_app = {"Company": "company", "Manager": "manager", "Application": "application"}
            for el in root:
                key = keep_app.get(_local(el.tag))
                text = (el.text or "").strip()
                if key and text:
                    app[key] = text
    return core, app


def _run_text(run_el) -> str:
    return "".join(t.text or "" for t in run_el.iter(qn("w:t")))


def _is_on(value: str | None) -> bool:
    return (value or "").strip().lower() not in {"0", "false", "off", "none"}


def _inspect_runs(container_el, where: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """返回 (隐藏文字命中, 白色字体命中)；where 为章节 / 页眉页脚标识。"""
    hidden: list[dict[str, Any]] = []
    white: list[dict[str, Any]] = []
    for run in container_el.iter(qn("w:r")):
        text = _run_text(run).strip()
        if not text:
            continue
        rpr = run.find(qn("w:rPr"))
        if rpr is None:
            continue
        vanish = rpr.find(qn("w:vanish"))
        if vanish is not None and _is_on(vanish.get(qn("w:val"))):
            hidden.append({"where": where, "snippet": text[:120]})
        color = rpr.find(qn("w:color"))
        if color is not None and (color.get(qn("w:val")) or "").strip().upper() in {"FFFFFF", "WHITE"}:
            white.append({"where": where, "snippet": text[:120]})
    return hidden, white


def _header_footer_scan(
    zf: zipfile.ZipFile, company_names: list[str]
) -> dict[str, Any]:
    texts: list[tuple[str, str]] = []
    image_parts: list[str] = []
    hidden: list[dict[str, Any]] = []
    white: list[dict[str, Any]] = []
    for name in sorted(zf.namelist()):
        if not _HEADER_FOOTER_RE.match(name):
            continue
        try:
            root = ET.fromstring(zf.read(name))
        except ET.ParseError:
            continue
        kind = "页眉" if "/header" in name else "页脚"
        lines = []
        for p in root.iter(W + "p"):
            line = "".join(t.text or "" for t in p.iter(W + "t")).strip()
            if line:
                lines.append(line)
        joined = "\n".join(lines)
        if joined:
            texts.append((kind, joined))
        images = len(list(root.iter(W + "drawing"))) + len(list(root.iter(W + "pict")))
        if images:
            image_parts.append(f"{kind}（{name.rsplit('/', 1)[-1]}）")
        h, w = _inspect_runs(root, kind)
        hidden.extend(h)
        white.extend(w)
    company_hits: list[dict[str, Any]] = []
    for kind, text in texts:
        comp = squash(text)
        for cname in company_names:
            key = squash(cname)
            if key and key in comp:
                company_hits.append({"where": kind, "snippet": _snippet(text, cname)})
    return {
        "company_hits": company_hits,
        "images": image_parts,
        "image_count": len(image_parts),
        "hidden": hidden,
        "white": white,
    }


def _snippet(text: str, needle: str, width: int = 36) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    idx = compact.find(needle)
    if idx < 0:
        return compact[: width * 2]
    a = max(0, idx - width)
    b = min(len(compact), idx + len(needle) + width)
    return ("…" if a > 0 else "") + compact[a:b] + ("…" if b < len(compact) else "")


def _dup_norm(text: str) -> str:
    return _DUP_PUNCT.sub("", text).lower()


def _shingles(text: str) -> set[str]:
    if len(text) < 2:
        return {text} if text else set()
    return {text[i : i + 2] for i in range(len(text) - 1)}


def _scan_document_body(
    doc: Document, company_names: list[str]
) -> dict[str, Any]:
    """遍历正文与表格，收集重复段落、公司名与隐藏/白色文字、修订痕迹。"""
    entries: list[dict[str, Any]] = []
    hidden: list[dict[str, Any]] = []
    white: list[dict[str, Any]] = []
    revisions: list[dict[str, Any]] = []
    company_hits: list[dict[str, Any]] = []
    section_title = "封面 / 未编号内容"
    section_seq = 0
    table_seq = 0

    def scan_element(el, where: str) -> None:
        nonlocal hidden, white, revisions
        h, w = _inspect_runs(el, where)
        hidden.extend(h)
        white.extend(w)
        for tag, label in _REVISION_TAGS.items():
            for node in el.iter(qn(f"w:{tag}")):
                text = "".join(t.text or "" for t in node.iter(qn("w:t"))).strip()
                if text or tag.endswith("Change"):
                    revisions.append(
                        {
                            "where": where,
                            "kind": label,
                            "snippet": text[:120] or label,
                        }
                    )

    def check_company(text: str, where: str) -> None:
        if not company_names:
            return
        comp = squash(text)
        for cname in company_names:
            key = squash(cname)
            if key and key in comp:
                company_hits.append({"where": where, "snippet": _snippet(text, cname)})

    for element in doc.element.body.iterchildren():
        tag = _local(element.tag)
        if tag == "p":
            par = Paragraph(element, doc)
            text = (par.text or "").strip()
            style = (par.style.name or "").strip() if par.style is not None else ""
            if text and (
                _HEADING_STYLE.match(style)
                or (len(text) <= 60 and _CHAPTER_TITLE.match(text))
            ):
                section_seq += 1
                section_title = text
                scan_element(element, f"第 {section_seq} 章《{text[:24]}》")
                continue
            where = f"第 {section_seq} 章《{section_title[:24]}》" if section_seq else section_title
            if text:
                check_company(text, where)
                entries.append({"where": where, "text": text, "kind": "paragraph"})
            scan_element(element, where)
        elif tag == "tbl":
            table = Table(element, doc)
            table_seq += 1
            # 合并单元格在 python-docx 的 row.cells 里会按网格列/行重复返回同一个 <w:tc>，
            # 不按底层 tc 去重的话，一格长文本会被当成“自己和自己完全重复”。
            seen_tc: set[int] = set()
            for row_idx, row in enumerate(table.rows, start=1):
                row_key = f"t{table_seq}:r{row_idx}"
                for cell in row.cells:
                    tc_id = id(cell._tc)
                    if tc_id in seen_tc:
                        continue
                    seen_tc.add(tc_id)
                    cell_text = (cell.text or "").strip().replace("\n", " ")
                    if not cell_text:
                        continue
                    where = (
                        f"第 {section_seq} 章《{section_title[:24]}》· 表格第 {row_idx} 行"
                        if section_seq
                        else f"{section_title} · 表格第 {row_idx} 行"
                    )
                    check_company(cell_text, where)
                    if len(cell_text) >= _DUP_MIN_CHARS:
                        entries.append(
                            {
                                "where": where,
                                "text": cell_text,
                                "kind": "table",
                                "row_key": row_key,
                            }
                        )
            scan_element(element, f"第 {section_seq} 章《{section_title[:24]}》")

    return {
        "entries": entries,
        "hidden": hidden,
        "white": white,
        "revisions": revisions,
        "company_hits": company_hits,
    }


def _digest(payload: Any, *, salt: str = "") -> str:
    raw = salt + json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _where_chapter_title(where: str) -> tuple[str, str]:
    """返回 (原始章标题, 归一化标题)。"""
    match = _CHAPTER_REF.search(where or "")
    if not match:
        return "", ""
    raw = match.group(1).strip()
    norm = _CN_CHAPTER_PREFIX.sub("", raw)
    norm = re.sub(r"[\s　（）()【】\[\]《》·—\-_]", "", norm)
    return raw, norm


def _classify_duplicate(group: dict[str, Any]) -> dict[str, str]:
    preview = str(group.get("preview") or "")
    if any(hint in preview for hint in _TEMPLATE_HINTS):
        return {"category": "template", "category_label": "模板说明"}
    raw_titles: list[str] = []
    norm_titles: list[str] = []
    chapter_keys: list[str] = []
    for loc in group.get("locations") or []:
        raw, norm = _where_chapter_title(str(loc.get("where") or ""))
        if raw:
            raw_titles.append(raw)
            chapter_keys.append(f"chapter:{raw}")
        elif norm:
            chapter_keys.append(f"title:{norm}")
        if norm:
            norm_titles.append(norm)
    # 「格式章重复」必须是跨章重复；同一章里的两段/两格重复应归正文实质重复
    across_chapters = len(set(chapter_keys)) >= 2
    if across_chapters and any("格式" in title or "模板" in title for title in raw_titles):
        return {"category": "format", "category_label": "格式章重复"}
    if across_chapters:
        for i, first in enumerate(norm_titles):
            for second in norm_titles[i + 1 :]:
                if first and second and (first in second or second in first):
                    return {"category": "format", "category_label": "格式章重复"}
    if any(hint in preview for hint in _STATUTORY_HINTS):
        return {"category": "template", "category_label": "模板说明"}
    return {"category": "content", "category_label": "正文实质重复"}


def _decorate_duplicates(groups: list[dict[str, Any]]) -> None:
    for group in groups:
        group.update(_classify_duplicate(group))
        canonical = {
            "kind": group.get("kind"),
            "similarity": group.get("similarity"),
            "count": group.get("count"),
            "preview": group.get("preview"),
            "locations": group.get("locations"),
        }
        group["id"] = _digest(canonical, salt="dup:id:")
        group["fingerprint"] = _digest(canonical, salt="dup:fp:")


def _is_template_hint(text: str) -> bool:
    """探测/生成用的固定模板提示：保留在正文，但不参与内部重复问题。"""
    return any(hint in (text or "") for hint in _TEMPLATE_HINTS)


def _distinct_row_entries(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一表格行内的不同列是并列字段（如招标要求与投标响应），不互相判重。"""
    kept: list[dict[str, Any]] = []
    seen_rows: set[str] = set()
    for row in rows:
        row_key = str(row.get("row_key") or "")
        if row_key:
            if row_key in seen_rows:
                continue
            seen_rows.add(row_key)
        kept.append(row)
    return kept


def find_duplicates(entries: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """同文档完全重复 + 高相似段落，返回 (分组, 是否因数量截断)。

    模板说明类提示（如每章重复的“请插入真实有效的扫描件”）只作为正文提示保留，
    不计入重复问题；分类后仍属于模板说明的法定套话也一并过滤，避免刷屏。
    """
    entries = [e for e in entries if not _is_template_hint(str(e.get("text") or ""))]
    candidate = []
    seen_norm: set[str] = set()
    for entry in entries:
        norm = _dup_norm(entry.get("text") or "")
        if len(norm) < _DUP_MIN_CHARS or norm in seen_norm:
            continue
        seen_norm.add(norm)
        candidate.append({**entry, "_norm": norm})
    truncated = len(candidate) > _DUP_MAX_PARAGRAPHS
    candidate = candidate[:_DUP_MAX_PARAGRAPHS]

    groups: list[dict[str, Any]] = []
    # 1) 完全重复：按归一化文本分组
    by_norm: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
    for entry in entries:
        norm = _dup_norm(entry.get("text") or "")
        if len(norm) < _DUP_MIN_CHARS:
            continue
        by_norm.setdefault(norm, []).append(entry)
    for rows in by_norm.values():
        if len(rows) < 2:
            continue
        rows = _distinct_row_entries(rows)
        if len(rows) < 2:
            continue
        rows = rows[:8]
        groups.append(
            {
                "kind": "exact",
                "similarity": 1.0,
                "count": len(rows),
                "preview": rows[0]["text"][:180],
                "locations": [
                    {"where": r["where"], "snippet": r["text"][:160]} for r in rows
                ],
            }
        )
        if len(groups) >= _DUP_MAX_GROUPS:
            break

    # 2) 高相似：字符二元组 Jaccard；与完全重复组不重复报
    shingle_cache: dict[str, set[str]] = {}
    grouped_norms = {n for n, rows in by_norm.items() if len(rows) >= 2}
    if len(groups) < _DUP_MAX_GROUPS:
        for i, first in enumerate(candidate):
            if first["_norm"] in grouped_norms:
                continue
            a = first["_norm"]
            sa = shingle_cache.setdefault(a, _shingles(a))
            for second in candidate[i + 1 :]:
                if second["_norm"] in grouped_norms:
                    continue
                if first.get("row_key") and first.get("row_key") == second.get("row_key"):
                    continue
                b = second["_norm"]
                if abs(len(a) - len(b)) > max(len(a), len(b)) * 0.35:
                    continue
                sb = shingle_cache.setdefault(b, _shingles(b))
                if not sa or not sb:
                    continue
                inter = len(sa & sb)
                if not inter:
                    continue
                score = inter / len(sa | sb)
                if score < _DUP_SIMILARITY:
                    continue
                groups.append(
                    {
                        "kind": "similar",
                        "similarity": round(score, 3),
                        "count": 2,
                        "preview": first["text"][:180],
                        "locations": [
                            {"where": first["where"], "snippet": first["text"][:160]},
                            {"where": second["where"], "snippet": second["text"][:160]},
                        ],
                    }
                )
                if len(groups) >= _DUP_MAX_GROUPS:
                    break
            if len(groups) >= _DUP_MAX_GROUPS:
                break
    _decorate_duplicates(groups)
    groups = [g for g in groups if g.get("category") != "template"]
    return groups, truncated


def _item(
    key: str,
    label: str,
    risk: str,
    count: int,
    message: str,
    *,
    suggestion: str,
    locations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "risk": risk,  # high | medium | low | pass
        "count": count,
        "message": message,
        "suggestion": suggestion,
        "locations": (locations or [])[:12],
    }


def _read_comments(zf: zipfile.ZipFile) -> list[dict[str, Any]]:
    if "word/comments.xml" not in zf.namelist():
        return []
    try:
        root = ET.fromstring(zf.read("word/comments.xml"))
    except ET.ParseError:
        return []
    comments: list[dict[str, Any]] = []
    for c in root.iter(W + "comment"):
        text = "".join(t.text or "" for t in c.iter(W + "t")).strip()
        comments.append(
            {
                "author": c.get(W + "author") or "",
                "date": c.get(W + "date") or "",
                "snippet": text[:120],
            }
        )
    return comments


def _core_author_item(core: dict[str, Any]) -> dict[str, Any]:
    author = core.get("author") or ""
    last_by = core.get("last_modified_by") or ""
    if not (author or last_by):
        return _item(
            "core_author",
            "文档作者 / 最后修改人",
            "pass",
            0,
            "未发现作者或最后修改人",
            suggestion="保持为空；导出后再次确认",
        )
    bits = []
    if author:
        bits.append(f"作者：{author}")
    if last_by:
        bits.append(f"最后修改人：{last_by}")
    return _item(
        "core_author",
        "文档作者 / 最后修改人",
        "high",
        len(bits),
        "文档属性仍保留个人信息（" + "；".join(bits) + "）",
        suggestion="在 Word「文件 → 信息 → 检查问题」中清除作者与最后修改人，或用导出时重置元数据",
        locations=[{"where": "文档属性", "snippet": "；".join(bits)}],
    )


def _doc_company_item(app: dict[str, Any]) -> dict[str, Any]:
    comp_meta = app.get("company") or ""
    manager = app.get("manager") or ""
    if not (comp_meta or manager):
        return _item(
            "doc_company",
            "文档属性中的单位 / 管理者",
            "pass",
            0,
            "文档属性未记录单位或管理者",
            suggestion="保持为空",
        )
    bits = []
    if comp_meta:
        bits.append(f"公司：{comp_meta}")
    if manager:
        bits.append(f"管理者：{manager}")
    return _item(
        "doc_company",
        "文档属性中的单位 / 管理者",
        "high",
        len(bits),
        "文档属性仍记录单位信息（" + "；".join(bits) + "）",
        suggestion="清除文档属性中的 Company / Manager 字段",
        locations=[{"where": "文档属性", "snippet": "；".join(bits)}],
    )


def _company_name_item(names: list[str], hits: list[dict[str, Any]], bid_mode: str) -> dict[str, Any]:
    if not names:
        return _item(
            "company_name",
            "正文 / 封面出现公司名",
            "pass",
            0,
            "未配置投标人公司名称，跳过正文公司名比对",
            suggestion="先在「投标人资料」填写公司名称后重新扫描",
        )
    if hits and bid_mode == "dark":
        return _item(
            "company_name",
            "正文 / 封面出现公司名",
            "high",
            len(hits),
            f"正文中命中投标人公司名 {len(hits)} 处，暗标场景可能暴露身份",
            suggestion="暗标要求匿名时，删除或替换正文与封面中的公司名称",
            locations=hits,
        )
    if hits:
        return _item(
            "company_name",
            "正文 / 封面出现公司名",
            "pass",
            0,
            f"命中投标人公司名 {len(hits)} 处；当前为明标项目，封面与落款可保留，不计为问题",
            suggestion="明标无需删除公司名；如果招标文件要求暗标或匿名，请切换为「暗标」后重新扫描",
            locations=hits,
        )
    return _item(
        "company_name",
        "正文 / 封面出现公司名",
        "pass",
        0,
        f"未在正文 / 封面发现配置的公司名（{names[0]}）",
        suggestion="若项目为暗标，仍需人工通读封面与落款",
    )


def _header_footer_item(
    hf_company: list[dict[str, Any]], hf_images: list[str], bid_mode: str = "dark"
) -> dict[str, Any]:
    if not (hf_company or hf_images):
        return _item(
            "header_footer_identity",
            "页眉页脚公司名 / Logo",
            "pass",
            0,
            "页眉页脚未发现公司名或图片",
            suggestion="保持页眉页脚只含项目信息",
        )
    locs = list(hf_company) + [
        {"where": "页眉 / 页脚", "snippet": f"含图片：{part}"} for part in hf_images
    ]
    if bid_mode != "dark":
        # 明标与「正文 / 封面公司名」口径保持一致：页眉页脚带公司名 / Logo 是正常版式，不计为问题
        return _item(
            "header_footer_identity",
            "页眉页脚公司名 / Logo",
            "pass",
            0,
            "页眉页脚命中公司名 / 图片；当前为明标项目，页眉页脚可保留公司名与 Logo，不计为问题",
            suggestion="明标无需处理；如果招标文件要求暗标或匿名，请切换为「暗标」后重新扫描",
            locations=locs,
        )
    count = len(hf_company) + len(hf_images)
    bits = []
    if hf_company:
        bits.append(f"公司名 {len(hf_company)} 处")
    if hf_images:
        bits.append(f"图片 {len(hf_images)} 处（可能是 Logo）")
    return _item(
        "header_footer_identity",
        "页眉页脚公司名 / Logo",
        "high" if hf_company else "medium",
        count,
        "页眉或页脚可能带出投标人身份：" + "，".join(bits),
        suggestion="暗标专用模板请去掉页眉页脚的 Logo 与公司名，只保留项目名称",
        locations=locs,
    )


def _suspicious_text_item(
    key: str,
    label: str,
    locations: list[dict[str, Any]],
    high_message: str,
    pass_message: str,
    suggestion: str,
) -> dict[str, Any]:
    return _item(
        key,
        label,
        "high" if locations else "pass",
        len(locations),
        high_message if locations else pass_message,
        suggestion=suggestion,
        locations=locations,
    )


def _comments_item(comments: list[dict[str, Any]]) -> dict[str, Any]:
    if not comments:
        return _item("comments", "批注", "pass", 0, "未发现批注", suggestion="保持无批注")
    locs = [
        {
            "where": c.get("author") or "批注",
            "snippet": (f"{c.get('date', '')} " + c.get("snippet", "")).strip(),
        }
        for c in comments
    ]
    return _item(
        "comments",
        "批注",
        "medium",
        len(comments),
        f"文档里还留有 {len(comments)} 条批注",
        suggestion="导出前在 Word 中删除全部批注",
        locations=locs,
    )


def _revisions_item(revisions: list[dict[str, Any]]) -> dict[str, Any]:
    if not revisions:
        return _item(
            "revisions", "修订痕迹", "pass", 0, "未发现修订痕迹", suggestion="保持修订已接受"
        )
    locs = [
        {"where": r["where"], "snippet": f"{r['kind']}：{r['snippet']}"} for r in revisions[:12]
    ]
    return _item(
        "revisions",
        "修订痕迹",
        "medium",
        len(revisions),
        f"发现 {len(revisions)} 处修订 / 属性变更痕迹（插入、删除等）",
        suggestion="在 Word「审阅 → 接受所有更改」并关闭修订后再导出",
        locations=locs,
    )


def _duplicates_item(duplicates: list[dict[str, Any]]) -> dict[str, Any]:
    if not duplicates:
        return _item(
            "duplicates",
            "文档内部重复段落",
            "pass",
            0,
            "未发现重复或高相似段落",
            suggestion="保持段落独立表述",
        )
    exact_n = sum(1 for g in duplicates if g["kind"] == "exact")
    similar_n = len(duplicates) - exact_n
    cats = Counter(str(g.get("category") or "content") for g in duplicates)
    bits = []
    if cats.get("content"):
        bits.append(f"正文实质重复 {cats['content']} 组")
    if cats.get("format"):
        bits.append(f"格式章重复 {cats['format']} 组")
    if cats.get("template"):
        bits.append(f"模板说明重复 {cats['template']} 组")
    locs = [
        {"where": g["locations"][0]["where"], "snippet": g["preview"]} for g in duplicates[:8]
    ]
    has_content = bool(cats.get("content"))
    return _item(
        "duplicates",
        "文档内部重复段落",
        "medium" if has_content else "low",
        len(duplicates),
        f"发现 {len(duplicates)} 组重复/高相似段落（完全重复 {exact_n} 组，高相似 {similar_n} 组；"
        + "，".join(bits)
        + "）",
        suggestion=(
            "优先核对正文实质重复；格式章与模板说明重复可确认接受或忽略"
            if has_content
            else "仅发现格式章或模板说明重复，多为标书格式章/模板提示，可逐组确认接受或忽略"
        ),
        locations=locs,
    )


def _decorate_items(items: list[dict[str, Any]]) -> None:
    for item in items:
        canonical = {
            "key": item.get("key"),
            "risk": item.get("risk"),
            "count": item.get("count"),
            "message": item.get("message"),
            "locations": item.get("locations"),
        }
        item["fingerprint"] = _digest(canonical, salt="item:fp:")


def scan_docx(
    data: bytes, *, company_names: list[str] | None = None, bid_mode: str = "open"
) -> dict[str, Any]:
    """扫描一份 docx 字节流，返回可直接落 JSONB / 给页面渲染的结构。"""
    names = [n.strip() for n in (company_names or []) if n and n.strip()]
    mode = bid_mode if bid_mode in {"open", "dark"} else "open"
    with zipfile.ZipFile(BytesIO(data)) as zf:
        core, app = _read_props(zf)
        header_footer = _header_footer_scan(zf, names)
        comments = _read_comments(zf)
    doc = Document(BytesIO(data))
    body = _scan_document_body(doc, names)
    hidden = body["hidden"] + header_footer["hidden"]
    white = body["white"] + header_footer["white"]
    revisions = body["revisions"]
    duplicates, truncated = find_duplicates(body["entries"])

    items = [
        _core_author_item(core),
        _doc_company_item(app),
        _company_name_item(names, body["company_hits"], mode),
        _header_footer_item(header_footer["company_hits"], header_footer["images"], mode),
        _suspicious_text_item(
            "hidden_text",
            "隐藏文字",
            hidden,
            f"发现 {len(hidden)} 处隐藏文字（w:vanish），评委看不到但文件里仍在",
            "未发现隐藏文字",
            "取消隐藏并删除隐藏内容后再导出",
        ),
        _suspicious_text_item(
            "white_text",
            "白色字体",
            white,
            f"发现 {len(white)} 处白色字体，可能被用来藏匿信息",
            "未发现白色字体",
            "检查白色字体的来源，确认无隐藏内容后改为正文颜色或删除",
        ),
        _comments_item(comments),
        _revisions_item(revisions),
        _duplicates_item(duplicates),
    ]

    _decorate_items(items)
    counts = {
        level: sum(1 for i in items if i["risk"] == level)
        for level in ("high", "medium", "low", "pass")
    }
    return {
        "items": items,
        "duplicates": duplicates,
        "stats": {
            "high": counts["high"],
            "medium": counts["medium"],
            "low": counts["low"],
            "pass": counts["pass"],
            "duplicate_groups": len(duplicates),
            "paragraphs": len(body["entries"]),
            "truncated": truncated,
        },
        "meta": {
            "core": core,
            "app": app,
            "company_names_checked": names,
            "bid_mode": mode,
            "comment_count": len(comments),
            "revision_count": len(revisions),
        },
    }


def company_names(session, tender=None) -> list[str]:
    """取投标人资料里的公司名称；项目内优先取其绑定的资料，未指定项目时合并全部资料。"""
    from sqlalchemy import select

    from app.core.models import BidderProfile
    from app.services import bidder_profiles

    if tender is not None:
        row = bidder_profiles.profile_for_tender(session, tender)
        rows = [row] if row is not None else []
    else:
        rows = list(session.scalars(select(BidderProfile).order_by(BidderProfile.id)))
    names: list[str] = []
    for row in rows:
        name = (row.company_name or "").strip()
        if name and name not in names:
            names.append(name)
    return names


# 样品 / 包装 / 演示等实物要求里也会出现“不得出现投标人名称”，那是实物标识要求，不是标书暗标
_NON_ANONYMITY_CONTEXT = ("样品", "外包装", "包装", "展板", "演示", "铭牌")


def detect_bid_mode(texts: list[tuple[int, str]]) -> tuple[str, list[dict[str, Any]]]:
    """从招标文件页面文本判断是否出现暗标/匿名要求，返回 (mode, 证据)。"""
    evidence: list[dict[str, Any]] = []
    for page_no, text in texts:
        body = text or ""
        for pattern in _DARK_PATTERNS:
            for match in pattern.finditer(body):
                keyword = match.group(0)
                start = max(0, match.start() - 24)
                end = min(len(body), match.end() + 24)
                window = body[start:end]
                if (
                    "暗标" not in keyword
                    and "匿名" not in keyword
                    and "暗标" not in window
                    and any(w in window for w in _NON_ANONYMITY_CONTEXT)
                ):
                    continue
                snippet = re.sub(r"\s+", " ", window).strip()
                evidence.append(
                    {
                        "page": page_no,
                        "keyword": keyword,
                        "snippet": ("…" if start > 0 else "") + snippet + ("…" if end < len(body) else ""),
                    }
                )
                break
            if len(evidence) >= 3:
                return "dark", evidence
    return ("dark" if evidence else "open"), evidence


def resolve_mode(session, tender) -> dict[str, Any]:
    from sqlalchemy import select

    from app.core.models import Page

    rows = session.execute(
        select(Page.page_no, Page.text).where(Page.tender_id == tender.id).order_by(Page.page_no)
    ).all()
    auto_mode, evidence = detect_bid_mode([(int(no), text or "") for no, text in rows])
    meta = tender.meta or {}
    selected = str(meta.get("anonymity_mode") or "auto")
    if selected not in _MODE_VALUES:
        selected = "auto"
    effective = selected if selected in {"open", "dark"} else auto_mode
    return {
        "selected": selected,
        "effective": effective,
        "source": "manual" if selected in {"open", "dark"} else "auto",
        "auto": auto_mode,
        "evidence": evidence,
        "labels": {"auto": "自动判断", "open": "明标", "dark": "暗标"},
    }


def _load_ignores(meta: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = meta.get("anonymity_ignores")
    if not isinstance(raw, dict):
        return {"items": {}, "duplicates": {}}
    return {
        "items": dict(raw.get("items") or {}) if isinstance(raw.get("items"), dict) else {},
        "duplicates": dict(raw.get("duplicates") or {})
        if isinstance(raw.get("duplicates"), dict)
        else {},
    }


def _get_tender(session, tender_id):
    from app.core.models import Tender

    tender = session.get(Tender, tender_id)
    if tender is None or tender.deleted_at is not None:
        raise RuntimeError("招标文件不存在")
    return tender


def set_mode(session, tender_id, mode: str) -> dict[str, Any]:
    if mode not in _MODE_VALUES:
        raise ValueError("不支持的标书模式")
    tender = _get_tender(session, tender_id)
    tender.meta = {**(tender.meta or {}), "anonymity_mode": mode}
    session.commit()
    return resolve_mode(session, tender)


def add_ignore(
    session, tender_id, *, kind: str, key: str, fingerprint: str, note: str = ""
) -> None:
    if kind not in {"item", "duplicate"}:
        raise ValueError("不支持的忽略类型")
    key = (key or "").strip()[:80]
    fingerprint = (fingerprint or "").strip()[:64]
    if not key or not fingerprint:
        raise ValueError("缺少忽略项目标识")
    tender = _get_tender(session, tender_id)
    meta = tender.meta or {}
    ignores = _load_ignores(meta)
    bucket = "items" if kind == "item" else "duplicates"
    ignores[bucket][key] = {
        "fingerprint": fingerprint,
        "ignored_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "note": (note or "").strip()[:160],
    }
    tender.meta = {**meta, "anonymity_ignores": ignores}
    session.commit()


def add_duplicate_ignores(
    session, tender_id, groups: list[dict[str, Any]], note: str = ""
) -> int:
    """批量接受多组重复段落，只写一次库、只重扫一次。"""
    tender = _get_tender(session, tender_id)
    meta = tender.meta or {}
    ignores = _load_ignores(meta)
    ignored_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    added = 0
    for group in groups:
        key = str(group.get("key") or "").strip()[:80]
        fingerprint = str(group.get("fingerprint") or "").strip()[:64]
        if not key or not fingerprint:
            continue
        ignores["duplicates"][key] = {
            "fingerprint": fingerprint,
            "ignored_at": ignored_at,
            "note": (note or "").strip()[:160],
        }
        added += 1
    if added == 0:
        raise ValueError("缺少要接受的重复段落")
    tender.meta = {**meta, "anonymity_ignores": ignores}
    session.commit()
    return added


def remove_ignore(session, tender_id, *, kind: str, key: str) -> None:
    if kind not in {"item", "duplicate"}:
        raise ValueError("不支持的忽略类型")
    key = (key or "").strip()[:80]
    tender = _get_tender(session, tender_id)
    meta = tender.meta or {}
    ignores = _load_ignores(meta)
    bucket = "items" if kind == "item" else "duplicates"
    ignores[bucket].pop(key, None)
    tender.meta = {**meta, "anonymity_ignores": ignores}
    session.commit()


def _apply_ignores(report: dict[str, Any], meta: dict[str, Any]) -> dict[str, Any]:
    ignores = _load_ignores(meta)

    active_dups: list[dict[str, Any]] = []
    ignored_dups: list[dict[str, Any]] = []
    for group in report.get("duplicates") or []:
        record = ignores["duplicates"].get(group.get("id"))
        if (
            isinstance(record, dict)
            and record.get("fingerprint") == group.get("fingerprint")
        ):
            ignored_dups.append(
                {
                    **group,
                    "kind": "duplicate",
                    "ignored_at": record.get("ignored_at") or "",
                    "note": record.get("note") or "",
                }
            )
        else:
            active_dups.append(group)
    report["duplicates"] = active_dups

    active_items: list[dict[str, Any]] = []
    ignored_items: list[dict[str, Any]] = []
    summary = _duplicates_item(active_dups)
    _decorate_items([summary])
    for item in report.get("items") or []:
        if item.get("key") == "duplicates":
            # 重复项汇总不再单独忽略；以逐组「接受此重复」为准，保持计数联动。
            active_items.append(summary)
            continue
        record = ignores["items"].get(item.get("key"))
        if (
            isinstance(record, dict)
            and item.get("risk") != "pass"
            and record.get("fingerprint") == item.get("fingerprint")
        ):
            ignored_items.append(
                {
                    **item,
                    "kind": "item",
                    "ignored_at": record.get("ignored_at") or "",
                    "note": record.get("note") or "",
                }
            )
        else:
            active_items.append(item)

    report["items"] = active_items
    stats = report.setdefault("stats", {})
    for level in ("high", "medium", "low", "pass"):
        stats[level] = sum(1 for item in active_items if item.get("risk") == level)
    stats["duplicate_groups"] = len(active_dups)
    report["ignored"] = {
        "items": ignored_items,
        "duplicates": ignored_dups,
        "total": len(ignored_items) + len(ignored_dups),
    }
    return report


def _norm_sec_title(text: str) -> str:
    norm = _CN_CHAPTER_PREFIX.sub("", (text or "").strip())
    return re.sub(r"[\s　（）()【】\[\]《》·—\-_]", "", norm)


def _enrich_report_sections(report: dict[str, Any], sections) -> None:
    sec_rows = [(sec, _norm_sec_title(sec.title or "")) for sec in sections]

    def match(where: str):
        _raw, norm_title = _where_chapter_title(where)
        if norm_title:
            for sec, norm in sec_rows:
                if norm and norm == norm_title:
                    return sec
            for sec, norm in sec_rows:
                if norm and (norm in norm_title or norm_title in norm):
                    return sec
        if "封面" in (where or ""):
            for sec, norm in sec_rows:
                if "封面" in norm:
                    return sec
        return None

    def enrich_locations(locations: list[dict[str, Any]] | None) -> None:
        for loc in locations or []:
            if not isinstance(loc, dict) or loc.get("section_id"):
                continue
            sec = match(str(loc.get("where") or ""))
            if sec is not None:
                loc["section_id"] = sec.id
                loc["section_seq"] = sec.seq

    for item in report.get("items") or []:
        enrich_locations(item.get("locations"))
    for group in report.get("duplicates") or []:
        enrich_locations(group.get("locations"))


def _empty_report(mode_info: dict[str, Any], *, not_ready: bool = False) -> dict[str, Any]:
    """没有正文可扫时的空报告：结构同正常报告，页面按空态 / 未就绪展示。"""
    return {
        "items": [],
        "duplicates": [],
        "stats": {
            "high": 0,
            "medium": 0,
            "low": 0,
            "pass": 0,
            "duplicate_groups": 0,
            "paragraphs": 0,
            "truncated": False,
        },
        "meta": {"bid_mode": mode_info["effective"], "mode": mode_info},
        "mode": mode_info,
        "not_ready": not_ready,
    }


def scan_tender(session, tender_id) -> dict[str, Any]:
    """按当前库里的正文与模板即时生成 docx，再跑暗标 + 内部重复扫描。"""
    from sqlalchemy import func, select

    from app.core.models import Section
    from app.export.template_store import resolve_project_template
    from app.services import pipeline

    tender = _get_tender(session, tender_id)
    mode_info = resolve_mode(session, tender)
    section_count = session.scalar(
        select(func.count()).select_from(Section).where(Section.tender_id == tender_id)
    )
    if not section_count:
        # 大纲还没生成章节：返回未就绪的空报告，而不是让导出层的 RuntimeError 把接口打成 500
        return _empty_report(mode_info, not_ready=True)
    gen, meta = pipeline.build_export_payload(tender_id)
    tpl = resolve_project_template(
        session, tender, effective_mode=mode_info["effective"]
    )["path"]
    from app.export import export_docx

    with tempfile.TemporaryDirectory(prefix="zhibiao_anonymity_") as tmp:
        out = Path(tmp) / "scan.docx"
        export_docx(gen, meta, out, None, template=tpl)
        data = out.read_bytes()
    report = scan_docx(
        data,
        company_names=company_names(session, tender=tender),
        bid_mode=mode_info["effective"],
    )
    sections = session.scalars(
        select(Section).where(Section.tender_id == tender_id).order_by(Section.seq)
    ).all()
    _enrich_report_sections(report, sections)
    report["mode"] = mode_info
    report["meta"] = {**report.get("meta", {}), "mode": mode_info}
    _apply_ignores(report, tender.meta or {})
    return report