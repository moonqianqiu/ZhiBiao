"""扫描件 OCR：检测无文本层页，按需调用第三方 OCR，把文字补回页文本。

实测口径（见 docs/reviews/2026-12-15-T41_印章检测与语义降级.md）：

- `PaddleOCR-VL-1.5` 只在 prompt 恰好是 `OCR:` 时输出干净，写长了会吐 `<|LOC_12|>` 内部标记；
- 它是 OCR 模型，不返回置信度、也不做印章判断；复杂表格仍可能错字；
- 所以这里只承诺“把扫描页的正文读出来”，结果标来源=OCR，不拿它判印章/表格。

数据出境双闸门：部署级 `AI_ALLOW_TEXT_EGRESS` + 每次显式 `allow_ai_egress=True`。
只送“无文本层”的页；有文本层的页、正常 PDF 永远不会发出去。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import pymupdf

from app.config import Settings, get_settings
from app.llm.vision import OCRClient
from app.parsing.clean import normalize_line
from app.parsing.pdf import TEXT_FLAGS

# 必须恰好是它：T41 实测 prompt 一长就吐内部定位标记，句子也不成句
OCR_PROMPT = "OCR:"
_OCR_TOKEN = re.compile(r"<\|[^|>]*\|>")

ProgressFn = Callable[[int, int, int], None]  # (done, total, page_no)


class OcrError(RuntimeError):
    """OCR 业务错误，路由层转成 4xx。"""


class OcrUnavailable(OcrError):
    """未配置 OCR 或部署关闭了数据出境。"""


@dataclass
class PageOcr:
    page_no: int
    text: str = ""
    status: str = "ok"  # ok | empty | failed
    error: str = ""


@dataclass
class OcrOutcome:
    pages: list[PageOcr] = field(default_factory=list)
    model: str = ""
    elapsed_ms: int = 0

    @property
    def texts(self) -> dict[int, str]:
        return {p.page_no: p.text for p in self.pages if p.status == "ok" and p.text.strip()}

    @property
    def ok_pages(self) -> list[int]:
        return [p.page_no for p in self.pages if p.status == "ok" and p.text.strip()]

    @property
    def empty_pages(self) -> list[int]:
        return [p.page_no for p in self.pages if p.status == "empty"]

    @property
    def failed(self) -> list[dict[str, Any]]:
        return [{"page": p.page_no, "error": p.error} for p in self.pages if p.status == "failed"]

    def summary(self, *, targets: list[int], skipped: int, max_pages: int, dpi: int) -> dict[str, Any]:
        return {
            "at": time.time(),
            "model": self.model,
            "dpi": dpi,
            "targets": len(targets),
            "max_pages": max_pages,
            "skipped": skipped,
            "elapsed_ms": self.elapsed_ms,
            "pages": self.ok_pages,
            "empty": self.empty_pages,
            "failed": self.failed,
        }


def available(cfg: Settings | None = None) -> tuple[bool, str]:
    """当前部署能不能用 OCR：返回（是否可用、不可用原因）。"""
    settings = cfg or get_settings()
    if not settings.ai_allow_text_egress:
        return False, "部署已禁用数据出境（AI_ALLOW_TEXT_EGRESS=false）"
    if not (settings.ai_base_url and settings.ai_api_key and settings.ocr_model):
        return False, "未配置 AI_API_KEY / OCR_MODEL"
    return True, ""


def egress_host(cfg: Settings | None = None) -> str:
    """页面上提示“发往哪个第三方”用的主机名。"""
    settings = cfg or get_settings()
    raw = (settings.ai_base_url or "").strip()
    if not raw:
        return ""
    return urlparse(raw).netloc or raw


def clean_ocr_text(raw: str) -> str:
    """去掉模型内部定位标记，逐行统一空白并丢掉空行。"""
    text = _OCR_TOKEN.sub("", raw or "")
    lines = [normalize_line(line) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


# 扫描页的图像面积覆盖率下限：低于它多半是空白页、目录线条或小图标，
# 不能因为清洗掉页眉页脚后没剩几个字就送去做 OCR。
SCAN_IMAGE_MIN_RATIO = 0.2


def is_thin_text(text: str | None, cfg: Settings | None = None) -> bool:
    """页面可抽取文本是否过少（没有成段中文/英文）。

    PDF 里常见的短章节页（如「10 技术方案（格式自拟）」）只有十几个字，
    但文本层是真实存在的，不能按固定字数阈值误判成扫描件。
    这里只判断文本层；是否算扫描页还要结合页面上有没有大幅图片。
    """
    settings = cfg or get_settings()
    raw = (text or "").strip()
    if len(raw) >= settings.ocr_page_min_chars:
        return False
    letters = re.findall(r"[\u4e00-\u9fffA-Za-z]", raw)
    return len(letters) < 6


def page_image_ratio(page: pymupdf.Page) -> float:
    """页面被栅格图片覆盖的面积占比（重叠图片合并计一次，结果封顶 1.0）。"""
    page_rect = page.rect
    area = abs(page_rect.get_area())
    if area <= 0:
        return 0.0
    rects: list[tuple[float, float, float, float]] = []
    for info in page.get_image_info(xrefs=True):
        bbox = info.get("bbox")
        if not bbox:
            continue
        rect = pymupdf.Rect(bbox) & page_rect
        if rect.is_empty:
            continue
        rects.append(
            (
                min(rect.x0, rect.x1),
                min(rect.y0, rect.y1),
                max(rect.x0, rect.x1),
                max(rect.y0, rect.y1),
            )
        )
    if not rects:
        return 0.0
    # 扫描线求矩形并集面积：重叠的图片区域只计一次
    xs = sorted({x for r in rects for x in (r[0], r[2])})
    covered = 0.0
    for x0, x1 in zip(xs, xs[1:]):
        if x1 <= x0:
            continue
        intervals = sorted((y0, y1) for rx0, y0, rx1, y1 in rects if rx0 < x1 and rx1 > x0)
        if not intervals:
            continue
        total_y = 0.0
        start, end = intervals[0]
        for y0, y1 in intervals[1:]:
            if y0 <= end:
                end = max(end, y1)
            else:
                total_y += end - start
                start, end = y0, y1
        total_y += end - start
        covered += (x1 - x0) * total_y
    return min(covered, area) / area


def page_has_scan_image(page: pymupdf.Page, *, min_ratio: float = SCAN_IMAGE_MIN_RATIO) -> bool:
    """页面是否有足够大的栅格图片，可视为扫描页的候选。"""
    return page_image_ratio(page) >= min_ratio


def is_scanned_page(text: str | None, cfg: Settings | None = None, *, has_image: bool) -> bool:
    """文本层过少且页面有大幅图片，才算扫描页。"""
    return has_image and is_thin_text(text, cfg)


def scanned_pages_in_texts(
    pairs: Iterable[tuple[int, str]],
    cfg: Settings | None = None,
    *,
    image_pages: Iterable[int],
) -> list[int]:
    """在给定文本页中筛出扫描页：文本过少且该页在 image_pages 里（有大幅图片）。"""
    settings = cfg or get_settings()
    with_image = {int(no) for no in image_pages}
    return sorted(
        int(no)
        for no, text in pairs
        if int(no) in with_image and is_thin_text(text, settings)
    )


def pdf_page_texts(pdf_path: str | Path) -> list[str]:
    """按页读取 PDF 文本层（不渲染、不发请求）。"""
    doc = pymupdf.open(str(pdf_path))
    try:
        return [page.get_text("text", flags=TEXT_FLAGS) or "" for page in doc]
    finally:
        doc.close()


def scanned_pages_in_pdf(
    pdf_path: str | Path,
    cfg: Settings | None = None,
    *,
    texts: Iterable[tuple[int, str]] | None = None,
) -> list[int]:
    """PDF 里真正的扫描页：文本过少，且该页确实有大幅栅格图片。

    ``texts`` 可传入入库后的清洗页文本；PDF 文本层里扫描页常只剩页眉页脚
    （如「公开公平公正诚信」+ 页码），用清洗后的文本才能识别出这些页；
    但空白页、卷首页、只有「附件：」的标题页没有大幅图片，不能再算扫描页。
    """
    settings = cfg or get_settings()
    doc = pymupdf.open(str(pdf_path))
    try:
        pairs = (
            [(int(no), text or "") for no, text in texts]
            if texts is not None
            else [(i, page.get_text("text", flags=TEXT_FLAGS) or "") for i, page in enumerate(doc, start=1)]
        )
        image_pages: set[int] = set()
        for no, text in pairs:
            no = int(no)
            if no in image_pages or not is_thin_text(text, settings):
                continue
            if 1 <= no <= doc.page_count and page_has_scan_image(doc[no - 1]):
                image_pages.add(no)
        return scanned_pages_in_texts(pairs, settings, image_pages=image_pages)
    finally:
        doc.close()


def processed_pages(meta_ocr: dict[str, Any] | None) -> set[int]:
    """已经处理过的页：成功 + 识别为空。失败页不算，允许用户重试。"""
    if not meta_ocr:
        return set()
    done: set[int] = set()
    for key in ("pages", "empty"):
        for value in meta_ocr.get(key) or []:
            try:
                done.add(int(value))
            except (TypeError, ValueError):
                continue
    return done


def pending_scanned(scanned: Iterable[int], meta_ocr: dict[str, Any] | None) -> list[int]:
    """还需要 OCR 的扫描页：无文本层、且之前没有成功/明确识别为空。"""
    done = processed_pages(meta_ocr)
    return sorted({int(no) for no in scanned if int(no) not in done})


def merge_summary(prev: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, Any]:
    """多轮 OCR 的信息合并：pages 与 empty 累加（已处理页不反复重试），其余字段以本轮为准。"""
    old = prev or {}
    merged = {**new}
    pages = {int(x) for x in (old.get("pages") or [])} | {int(x) for x in (new.get("pages") or [])}
    empty = {int(x) for x in (old.get("empty") or [])} | {int(x) for x in (new.get("empty") or [])}
    merged["pages"] = sorted(pages)
    merged["empty"] = sorted(empty - pages)
    return merged


def _ocr_page(client: OCRClient, png: bytes, page_no: int) -> PageOcr:
    """单页 OCR：失败（超时/网关/模型不支持）收敛为 failed，不拖垮整批。"""
    try:
        result = client.read_page(png, prompt=OCR_PROMPT)
        text = clean_ocr_text(result.text)
        return PageOcr(page_no=page_no, text=text, status="ok" if text else "empty")
    except Exception as exc:  # noqa: BLE001 - 单页失败记录原因，留待重试
        return PageOcr(page_no=page_no, status="failed", error=f"{type(exc).__name__}: {exc}"[:300])


def recognize(
    pdf_path: str | Path,
    page_nos: list[int],
    cfg: Settings | None = None,
    on_progress: ProgressFn | None = None,
) -> OcrOutcome:
    """逐页渲染并并发调用 OCR；单页失败不中断，记录原因留待重试。

    实测 PaddleOCR-VL-1.5 单页要 75~90 秒、并发请求互不拖慢，所以先在主线程
    （PyMuPDF 非线程安全）把页渲染成 PNG，再交给线程池并发发请求。
    """
    settings = cfg or get_settings()
    ok, reason = available(settings)
    if not ok:
        raise OcrUnavailable(reason)
    if not page_nos:
        return OcrOutcome(pages=[], model=settings.ocr_model, elapsed_ms=0)

    client = OCRClient(settings)
    started = time.time()
    total = len(page_nos)

    rendered: list[tuple[int, bytes | None, str]] = []
    doc = pymupdf.open(str(pdf_path))
    try:
        for page_no in page_nos:
            if page_no < 1 or page_no > doc.page_count:
                rendered.append(
                    (page_no, None, f"ValueError: 页码 {page_no} 超出 PDF 范围（共 {doc.page_count} 页）")
                )
                continue
            try:
                png = doc[page_no - 1].get_pixmap(dpi=settings.ocr_render_dpi, alpha=False).tobytes("png")
                rendered.append((page_no, png, ""))
            except Exception as exc:  # noqa: BLE001 - 单页渲染失败同样只记该页
                rendered.append((page_no, None, f"{type(exc).__name__}: {exc}"[:300]))
    finally:
        doc.close()

    outcomes: dict[int, PageOcr] = {}
    done = 0
    pending_png = sum(1 for _, png, _ in rendered if png is not None)
    workers = max(1, min(int(settings.ocr_concurrency), pending_png or 1))
    executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="zb-ocr")
    try:
        futures = {}
        for page_no, png, err in rendered:
            if png is None:
                outcomes[page_no] = PageOcr(page_no=page_no, status="failed", error=err)
            else:
                futures[executor.submit(_ocr_page, client, png, page_no)] = page_no
        # 渲染就失败的页先回调一次进度，保证 total 次进度不重不漏
        for page_no, png, _ in rendered:
            if png is None:
                done += 1
                if on_progress is not None:
                    on_progress(done, total, page_no)
        for future in as_completed(futures):
            result = future.result()
            outcomes[result.page_no] = result
            done += 1
            if on_progress is not None:
                # 在异常路径外调用：上层用取消异常（JobCancelled）打断时不能被吞掉
                on_progress(done, total, result.page_no)
    except BaseException:
        # 取消/中断时不等待已经排队的页继续请求
        executor.shutdown(wait=False, cancel_futures=True)
        raise
    executor.shutdown(wait=True)
    return OcrOutcome(
        pages=[outcomes[no] for no in page_nos],
        model=settings.ocr_model,
        elapsed_ms=int((time.time() - started) * 1000),
    )


# ---- OCR 文本缓存：主招标文件与素材库重跑/多轮时靠它保留已识别页 ----------------


def tender_cache_path(tender_id: UUID, cfg: Settings | None = None) -> Path:
    settings = cfg or get_settings()
    return settings.upload_dir / f"{tender_id}.ocr.json"


def load_cache(path: str | Path) -> dict[int, str]:
    file = Path(path)
    if not file.is_file():
        return {}
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[int, str] = {}
    for key, value in (data.get("pages") or {}).items():
        try:
            text = str(value or "").strip()
        except Exception:  # noqa: BLE001 - 坏缓存当没有
            continue
        if text:
            out[int(key)] = text
    return out


def save_cache(path: str | Path, pages: dict[int, str], *, model: str = "", at: float | None = None) -> Path:
    """原子写入缓存；只保留非空页。"""
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "model": model,
        "at": at if at is not None else time.time(),
        "pages": {str(no): text for no, text in sorted(pages.items()) if text.strip()},
    }
    tmp = file.with_name(file.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(file)
    return file


def merge_cache(path: str | Path, texts: dict[int, str], *, model: str = "", at: float | None = None) -> dict[int, str]:
    """把新一轮识别结果并入已有缓存（重跑 full 时不能把上一轮的页丢掉）。"""
    merged = load_cache(path)
    merged.update({int(no): text for no, text in texts.items() if text.strip()})
    save_cache(path, merged, model=model, at=at)
    return merged


def clear_cache(path: str | Path) -> None:
    Path(path).unlink(missing_ok=True)