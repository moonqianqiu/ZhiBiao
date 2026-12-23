"""给体检的 docx 定页码：渲染成 PDF，把每个章节标题落到页上。

docx 本身没有"页"——分页由渲染器决定。所以这里先把 docx 渲一份 PDF（后端见
`app/export/render.py`：auto 按 Word → WPS → LibreOffice 顺序尝试），再按标题把章节映射到页：

1. 优先用 PDF 书签（Word 的 Heading 样式会被转成 outline，标题一字不差）；
2. 书签对不上时退回全文搜索（比较前先抹掉所有空白，取文本按位置排序防乱序）；
3. 搜索按章节顺序向后推进，避免同名标题都落到第一次出现的那页；
4. 页脚印了「第 N 页」就用它（跟 Word 里看到的一致），没印才退回 PDF 页序。

渲染失败（没有可用后端、文件太大超时）不抛给调用方，返回 `error`，由页面提示“这次没算出页码”。
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from app.config import get_settings
from app.docx_in import seal
from app.export.render import backend_tag, convert_to_pdf
from app.export.soffice import footer_numbers

# 缓存里最多留多少份渲染结果（按 mtime 淘汰最旧的）。一份 210 页的 PDF 约 5–10 MB。
CACHE_LIMIT = 40


@dataclass
class PageMap:
    page_count: int = 0
    # 每章标题所在页：优先页脚印的页码，否则 PDF 页序（都从 1 起）
    labels: list[int | None] = field(default_factory=list)
    # 同样的位置，但始终是 PDF 页序，便于核对
    pages: list[int | None] = field(default_factory=list)
    # 逐页页脚页码（读不到 None），给 R19 判“页码是否从 1 起、是否连续”
    footer: list[int | None] = field(default_factory=list)
    source: str = "index"  # footer / index
    error: str | None = None
    # 章节起始页里检出红色印章的 PDF 页序（本地像素识别，只作证据）
    seal_pages: list[int] = field(default_factory=list)
    seal_note: str | None = None
    # 这份 docx 是复用上次渲染（hit）还是这次现渲（miss）
    render_cache: str = "miss"


def _norm(text: str) -> str:
    return "".join(text.split())


def _cache_dir() -> Path:
    return get_settings().render_cache_dir


def _cached_pdf(docx_bytes: bytes) -> Path:
    # 缓存键带上渲染后端：Word 与 LibreOffice 的分页可能差一两页，不能互相复用
    digest = hashlib.sha256(docx_bytes).hexdigest()
    return _cache_dir() / f"{digest}-{backend_tag()}.pdf"


def _prune_cache(limit: int = CACHE_LIMIT) -> None:
    """超出上限按 mtime 删最旧的；缓存只是加速，删错最多多渲一次。"""
    try:
        files = sorted(_cache_dir().glob("*.pdf"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    for old in files[: max(0, len(files) - limit)]:
        with contextlib.suppress(OSError):
            old.unlink()
    # 写入过程中被中断会留下 .tmp，正常路径自己会删；这里只清一小时前的，别抢别人正在写的
    cutoff = time.time() - 3600
    for leftover in _cache_dir().glob("*.tmp"):
        try:
            if leftover.stat().st_mtime < cutoff:
                leftover.unlink()
        except OSError:
            pass


def _render_pdf(docx_bytes: bytes, tmp: Path) -> tuple[Path, str]:
    """拿到这份 docx 的 PDF：命中缓存就直接用，否则渲染一份并写进缓存。"""
    cached = _cached_pdf(docx_bytes)
    if cached.exists():
        return cached, "hit"
    src = tmp / "bid.docx"
    src.write_bytes(docx_bytes)
    pdf = convert_to_pdf(src, tmp)
    try:
        cached.parent.mkdir(parents=True, exist_ok=True)
        # 每次用独立临时名：两个上传撞同一份文件时，别让两个进程写同一个 .tmp
        handle, staging_name = tempfile.mkstemp(dir=str(cached.parent), suffix=".tmp")
        os.close(handle)
        staging = Path(staging_name)
        try:
            shutil.copyfile(pdf, staging)
            staging.replace(cached)  # 原子替换，别让并发的读者看到半份文件
        finally:
            staging.unlink(missing_ok=True)
        _prune_cache()
    except OSError:
        pass  # 缓存写不进去不影响这次体检
    return pdf, "miss"


def match_titles(
    titles: list[str],
    pages_text: list[str],
    toc: list[tuple[int, str, int]] | list[list] | None = None,
) -> list[int | None]:
    """纯函数：给定章节标题与每页文本（都已归一），返回每章的 PDF 页序（1 起，找不到 None）。"""
    toc = toc or []
    out: list[int | None] = []
    cursor = 0
    for title in titles:
        key = _norm(title)
        found: int | None = None
        if key:
            # 在剩下的书签里往后找；找不到也**不推进** cursor——
            # 像“封面及未编号内容”这种自造标题本来就不在书签里，不能因此把后面的都错过。
            for index in range(cursor, len(toc)):
                entry = toc[index]
                if _norm(str(entry[1])) == key:
                    found = int(entry[2])
                    cursor = index + 1
                    break
            if found is None:
                # 从上一章所在页开始找，避免同名标题全落到第一处。
                # 同一页里并排两章是正常的，所以“落在上一章同一页”时先往后找一次，
                # 后面还有同名标题才用后面的页，没有就认这一页。
                prev = out[-1] if out else None
                start = (prev - 1) if prev else 0
                for index in range(max(0, start), len(pages_text)):
                    if key in pages_text[index]:
                        found = index + 1
                        if found == prev:
                            for later in range(index + 1, len(pages_text)):
                                if key in pages_text[later]:
                                    found = later + 1
                                    break
                        break
                if found is None:
                    for index, text in enumerate(pages_text):
                        if key in text:
                            found = index + 1
                            break
        out.append(found)
    return out


def locate(docx_bytes: bytes, titles: list[str], *, timeout_note: str = "") -> PageMap:
    """渲染 + 定位。任何异常都收敛到 `PageMap.error`，不影响体检本身出结论。

    同一个文件（内容哈希一致）第二次跑体检查直接用上次渲的 PDF，S2 那种 210 页的
    省 20 秒左右。缓存按内容与渲染后端寻址（Word / LibreOffice 分页可能不同），
    换渲染器版本或改字体导致排版变化时要手删 `data/cache/render`。
    """
    try:
        with tempfile.TemporaryDirectory(prefix="zhibiao_bidcheck_") as tmp:
            pdf, cache_state = _render_pdf(docx_bytes, Path(tmp))
            with pymupdf.open(str(pdf)) as doc:
                page_count = doc.page_count
                # sort=True 很关键：中文在 LO 渲出的 PDF 里会按排版块乱序吐字，
                # 不排序时“投标文件（资格证明文件）封面”会被拆成“投 文件（ 格 明文件）封面 标 资 证”。
                pages_text = [_norm(page.get_text("text", sort=True)) for page in doc]
                toc = [tuple(x) for x in doc.get_toc(simple=True)]
            footer = footer_numbers(pdf)
            pages = match_titles(titles, pages_text, toc)
            # 章页顺带看有没有红章：同一份 PDF，不用再渲一次。
            # 扫“第一个章起始页 ~ 末页”——印章大多落在章尾，只扫起始页会漏。
            first = next((p for p in pages if p), None)
            seal_pages, seal_note = seal.scan_pdf(pdf, range(first, page_count + 1) if first else [])
    except Exception as exc:  # noqa: BLE001 - 渲染是增强项，不能让它把体检拖挂
        return PageMap(error=f"{type(exc).__name__}: {exc}{timeout_note}")

    has_footer = any(n for n in footer)
    labels = [
        (footer[p - 1] if page_ok(p, footer) and has_footer else p) for p in pages
    ]
    return PageMap(
        page_count=page_count,
        labels=labels,
        pages=pages,
        footer=footer,
        source="footer" if has_footer else "index",
        seal_pages=seal_pages,
        seal_note=seal_note,
        render_cache=cache_state,
    )


def page_ok(page: int | None, footer: list[int | None]) -> bool:
    return bool(page) and 1 <= page <= len(footer) and footer[page - 1] is not None