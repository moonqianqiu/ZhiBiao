"""调用本地免安装的 LibreOffice（tools/libreoffice）把 docx 渲染成 PDF。

用途有两个：定目录页码（Word 域在 LibreOffice 里不会自动更新）、导出后自查版面。
Office 的 COM 自动化在这种环境里常被更新流程挡住，LibreOffice 更省事。
"""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

import pymupdf


def soffice_exe() -> Path | None:
    env = os.environ.get("ZHIBIAO_SOFFICE")
    if env and Path(env).exists():
        return Path(env)
    root = Path(__file__).resolve().parents[2]
    candidate = root / "tools" / "libreoffice" / "extracted" / "program" / "soffice.exe"
    return candidate if candidate.exists() else None


def convert_to_pdf(docx_path: str | Path, out_dir: str | Path | None = None) -> Path:
    exe = soffice_exe()
    if exe is None:
        raise RuntimeError("找不到 LibreOffice：设置环境变量 ZHIBIAO_SOFFICE 指向 soffice.exe")
    docx_path = Path(docx_path)
    out_dir = Path(out_dir or docx_path.parent)
    out_dir.mkdir(parents=True, exist_ok=True)
    profile = Path(tempfile.gettempdir()) / "zhibiao_lo_profile"
    subprocess.run(
        [
            str(exe),
            f"-env:UserInstallation=file:///{profile.as_posix()}",
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(docx_path),
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    pdf = out_dir / (docx_path.stem + ".pdf")
    if not pdf.exists():
        raise RuntimeError(f"LibreOffice 没有产出 PDF：{pdf}")
    return pdf


def _norm(text: str) -> str:
    return "".join(text.split())


FOOTER_FULL = re.compile(r"第\s*(\d+)\s*页\s*共\s*(\d+)\s*页")
FOOTER_NUM = re.compile(r"第\s*(\d+)\s*页")


def judge_footer_numbers(numbers: list[int | None], page_count: int) -> dict:
    """纯函数：给定每页页码（无则 None），判断是否从 1 起、是否连续。"""
    numbered = [n for n in numbers if n is not None]
    missing = [i + 1 for i, n in enumerate(numbers) if n is None]
    jumps: list[str] = []
    if numbered:
        if numbered[0] != 1:
            jumps.append(f"首个页码是 {numbered[0]}，不是 1")
        expected = numbered[0]
        for index, value in enumerate(numbers):
            if value is None:
                continue
            if value != expected:
                jumps.append(f"第 {index + 1} 页应为 {expected}，实际 {value}")
            expected = value + 1
    ok = bool(numbered) and not jumps and all(m == 1 for m in missing)
    return {
        "page_count": page_count,
        "numbered": len(numbered),
        "first": numbered[0] if numbered else None,
        "last": numbered[-1] if numbered else None,
        "missing_pages": missing,
        "jumps": jumps,
        "ok": ok,
    }


def footer_numbers(pdf_path: str | Path) -> list[int | None]:
    """逐页读页脚页码（读不到记 None）。「第 N 页 共 M 页」和「第 N 页」都认。"""
    numbers: list[int | None] = []
    with pymupdf.open(str(pdf_path)) as doc:
        for page in doc:
            # 只读页面下部 15%：页脚在这里，可以避开正文里“见第 12 页”这类引用。
            # 底部整块空白（如只有图形的封面）时才退回全文。
            rect = page.rect
            clip = pymupdf.Rect(0, rect.height * 0.85, rect.width, rect.height)
            text = page.get_text("text", clip=clip)
            if not text.strip():
                text = page.get_text("text")
            match = FOOTER_FULL.search(text) or FOOTER_NUM.search(text)
            numbers.append(int(match.group(1)) if match else None)
    return numbers


def scan_footer_pages(pdf_path: str | Path) -> dict:
    """扫描渲染后 PDF 的页脚页码，核对编号是否从 1 起、是否连续。

    Word 的 PAGE 域在 LibreOffice 里会渲染成「第 N 页 共 M 页」文本，可直接读；
    但 NUMPAGES 在 LO 里常见 N+1（打开 Word 会重算正确），所以这里只校 N，
    不校 M。封面按设计不编页码，允许第 1 页没有页码。
    """
    numbers = footer_numbers(pdf_path)
    with pymupdf.open(str(pdf_path)) as doc:
        page_count = doc.page_count
    return judge_footer_numbers(numbers, page_count)


def locate_toc_pages(pdf_path: str | Path, gen: dict) -> list[int]:
    """找每个标题所在页，返回与 plan_headings 对齐的页码（正文页码，从 1 起）。

    LibreOffice 渲染出的中文有时按字符拆散，直接搜文本不可靠；优先用 PDF 书签（Word 的
    Heading 样式会转成 outline），匹配不上再退回全文搜索。
    """
    from app.export.docx import plan_headings

    plan = plan_headings(gen.get("sections", []))
    with pymupdf.open(str(pdf_path)) as doc:
        toc = doc.get_toc(simple=True)
        pages_text = [_norm(page.get_text("text")) for page in doc]

    raw: list[int] = []
    cursor = 0
    for _level, display, _sec in plan:
        key = _norm(display)
        found = 0
        while cursor < len(toc):
            if _norm(toc[cursor][1]) == key:
                found = toc[cursor][2]
                cursor += 1
                break
            cursor += 1
        if not found:
            for index, text in enumerate(pages_text):
                if key and key in text:
                    found = index + 1
                    break
        raw.append(found)

    if raw and raw[0]:
        # 封面不编页码，第一个标题所在的 PDF 页就是正文第 1 页
        offset = raw[0] - 1
        return [max(1, page - offset) if page else 0 for page in raw]
    return [0] * len(raw)
