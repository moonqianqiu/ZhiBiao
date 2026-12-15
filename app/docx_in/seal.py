"""红色印章检测：本地算，不联网、不出境。

体检的 docx 会被渲成 PDF 用来定页码，顺带就能在这一步看“这页有没有红章”。
投标文件里的公章绝大多数是红色圆章，所以判据是像素级的：

1. 渲成 50dpi 的灰度图即可（章是红色，灰阶里比正文重），但这里仍取 RGB 以判红；
2. 红色掩膜 → 膨胀（桥接章圈与章内文字之间的空隙，约 4mm）→ 连通域；
3. 按“24–62mm 见方、长宽比接近 1、红色密度适中”筛出印章候选。

只做“有没有”，不认章上的字、不判真伪。所以结果只作证据：页面提示“N 页检出红色印章”，
R21 用它抵消“签字盖章未落实”的误报（真盖过章的扫描件本来就不该报这条）。
"""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Iterable

import pymupdf

MM_PER_INCH = 25.4

# 公章常见 40mm（±5mm），膨胀会外扩约 8mm，区间放宽一点
MIN_MM = 24.0
MAX_MM = 62.0
MIN_RATIO = 0.6
MAX_RATIO = 1.7
MIN_DENSITY = 0.05  # 纯色块（横幅、logo 底）密度近 1，要排除
MAX_DENSITY = 0.75
MIN_RED_PIXELS = 120  # 一页零星几个红字不值得往下算
DILATE_ROUNDS = 8  # 50dpi 下每轮 1px，8 轮 ≈ 4mm


def _red_points(pix: pymupdf.Pixmap) -> set[tuple[int, int]]:
    """收集“红墨”像素。判据：R 明显高于 G/B，且不是暗淡的深红底。"""
    n, w, h, data = pix.n, pix.width, pix.height, pix.samples
    points: set[tuple[int, int]] = set()
    for y in range(h):
        base = y * w * n
        for x in range(w):
            i = base + x * n
            r, g, b = data[i], data[i + 1], data[i + 2]
            if r > 110 and r - (g if g > b else b) > 40:
                points.add((x, y))
    return points


def _dilate(points: set[tuple[int, int]], rounds: int) -> set[tuple[int, int]]:
    for _ in range(rounds):
        grown = set(points)
        for x, y in points:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    grown.add((x + dx, y + dy))
        points = grown
    return points


def _components(points: set[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    seen: set[tuple[int, int]] = set()
    out: list[list[tuple[int, int]]] = []
    for start in points:
        if start in seen:
            continue
        queue = deque([start])
        seen.add(start)
        block = []
        while queue:
            x, y = queue.popleft()
            block.append((x, y))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nb = (x + dx, y + dy)
                    if nb in points and nb not in seen:
                        seen.add(nb)
                        queue.append(nb)
        out.append(block)
    return out


def detect(pix: pymupdf.Pixmap, dpi: int = 50) -> list[dict]:
    """纯函数：给一页位图，返回印章候选（含尺寸与密度，便于排查误报）。"""
    raw = _red_points(pix)
    if len(raw) < MIN_RED_PIXELS:
        return []

    mm_per_px = MM_PER_INCH / dpi
    candidates = []
    for block in _components(_dilate(raw, DILATE_ROUNDS)):
        xs = [p[0] for p in block]
        ys = [p[1] for p in block]
        w_px = max(xs) - min(xs) + 1
        h_px = max(ys) - min(ys) + 1
        w_mm, h_mm = w_px * mm_per_px, h_px * mm_per_px
        if not (MIN_MM <= w_mm <= MAX_MM and MIN_MM <= h_mm <= MAX_MM):
            continue
        ratio = w_mm / h_mm if h_mm else 0
        if not (MIN_RATIO <= ratio <= MAX_RATIO):
            continue
        ink = sum(1 for p in block if p in raw)
        density = ink / (w_px * h_px)
        if not (MIN_DENSITY <= density <= MAX_DENSITY):
            continue
        candidates.append(
            {"w_mm": round(w_mm, 1), "h_mm": round(h_mm, 1), "density": round(density, 2)}
        )
    return candidates


def scan_pdf(
    pdf_path: Path | str,
    pages: Iterable[int | None],
    *,
    dpi: int = 50,
    max_pages: int = 60,
) -> tuple[list[int], str | None]:
    """扫给定页，返回检出红章的 PDF 页序（1 起）与备注。

    两道筛：先用 25dpi 小图看整页有没有红（大多数页没有，省掉逐像素细扫），
    有红才按 50dpi 走完整判定。任何异常都收敛成备注，不抛给体检——
    印章只是加分证据，不能把体检拖挂。
    """
    wanted = sorted({p for p in pages if p and p > 0})
    if not wanted:
        return [], None
    if len(wanted) > max_pages:
        wanted = wanted[:max_pages]
    found: list[int] = []
    try:
        with pymupdf.open(str(pdf_path)) as doc:
            for page_no in wanted:
                if page_no > doc.page_count:
                    continue
                thumb = doc[page_no - 1].get_pixmap(dpi=25, colorspace=pymupdf.csRGB)
                if len(_red_points(thumb)) < 20:
                    continue
                pix = doc[page_no - 1].get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB)
                if detect(pix, dpi=dpi):
                    found.append(page_no)
    except Exception as exc:  # noqa: BLE001 - 增强项，失败就当作没检出
        return found, f"{type(exc).__name__}: {exc}"
    return found, None