"""模板样例预览：用真实导出流程套一份小样，渲染成逐页 PNG。

预览完全在本地完成（Word COM 或 LibreOffice → PDF → PyMuPDF 图片），
不调用外部 AI，也不把模板或样例发送到第三方。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

import pymupdf

from app.config import get_settings
from app.export.render import backend_tag, convert_to_pdf
from app.export.template_store import (
    builtin_template_info,
    get_library_template,
    library_template_path,
)

PREVIEW_VERSION = "template-preview-v3"
PREVIEW_DPI = 110
PREVIEW_MAX_PAGES = 6
_CACHE_LIMIT = 24


def _sample_payload(template_info: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    mode = str(template_info.get("bid_mode") or "both")
    bidder = "北京示例环境科技有限公司" if mode == "open" else "示例投标人（匿名）"
    gen = {
        "sections": [
            {
                "title": "商务响应说明",
                "blocks": [
                    {
                        "type": "text",
                        "text": (
                            "致：示例招标人\n"
                            "我方已认真阅读招标文件，愿意按照招标文件要求参加本项目投标，并郑重承诺所提交的全部材料真实、完整、有效。\n"
                            "投标人（盖章）：\n"
                            "法定代表人或授权代表（签字）：\n"
                            "日期：2026 年 12 月 20 日"
                        ),
                    }
                ],
                "body": "",
            },
            {
                "title": "项目实施方案",
                "blocks": [
                    {
                        "type": "text",
                        "text": (
                            "一、总体思路\n"
                            "本项目围绕服务目标建立清晰的组织分工与进度计划，确保各项任务按期保质完成。"
                        ),
                    },
                    {
                        "type": "table",
                        "rows": [
                            ["序号", "工作内容", "完成标准"],
                            ["1", "需求确认", "形成确认清单"],
                            ["2", "组织实施", "按计划节点推进"],
                            ["3", "验收交付", "资料齐全并完成复核"],
                        ],
                    },
                ],
                "body": "",
            },
        ]
    }
    meta = {
        "project_code": "ZB-2026-001",
        "project_name": "2026 年度示例服务采购项目",
        "tenderer": "示例招标人单位",
        "bidder": bidder,
        "date": "2026-12-20",
    }
    return gen, meta


def _resolve_template(template_id: str) -> tuple[dict[str, Any], Path | None]:
    if template_id in ("__builtin__", "builtin", ""):
        return builtin_template_info(), None
    entry = get_library_template(template_id)
    if entry is None:
        raise LookupError("模板不存在，可能已被删除")
    path = library_template_path(template_id)
    if not path.is_file():
        raise LookupError("模板文件缺失，无法生成预览")
    return entry, path


def _cache_dir_for(template_id: str, path: Path | None) -> Path:
    raw = path.read_bytes() if path is not None else template_id.encode("utf-8")
    digest = hashlib.sha256(
        raw + b"|" + PREVIEW_VERSION.encode("utf-8") + b"|" + backend_tag().encode("utf-8")
    ).hexdigest()[:24]
    return get_settings().render_cache_dir / "template_preview" / digest


def _prune_cache(keep: int = _CACHE_LIMIT) -> None:
    root = get_settings().render_cache_dir / "template_preview"
    if not root.is_dir():
        return
    try:
        dirs = sorted(root.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    for old in dirs[keep:]:
        for f in sorted(old.glob("*")):
            try:
                f.unlink()
            except OSError:
                pass
        try:
            old.rmdir()
        except OSError:
            pass


def _read_cached(cache_dir: Path, template_id: str, template_name: str) -> dict[str, Any] | None:
    meta_path = cache_dir / "meta.json"
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        shown = int(meta.get("shown_pages") or 0)
        pages: list[dict[str, Any]] = []
        for i in range(shown):
            png = cache_dir / f"page-{i + 1}.png"
            if not png.is_file():
                return None
            pages.append(
                {
                    "page": i + 1,
                    "image": "data:image/png;base64,"
                    + base64.b64encode(png.read_bytes()).decode("ascii"),
                }
            )
    except Exception:  # noqa: BLE001 - 缓存坏了就重新渲染
        return None
    return {
        "template_id": template_id,
        "template_name": template_name,
        "page_count": int(meta.get("page_count") or shown),
        "shown_pages": shown,
        "truncated": bool(meta.get("truncated")),
        "renderer": str(meta.get("renderer") or ""),
        "cached": True,
        "pages": pages,
    }


def _write_meta(cache_dir: Path, meta: dict[str, Any]) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    handle, staging_name = tempfile.mkstemp(dir=str(cache_dir), suffix=".tmp")
    os.close(handle)
    staging = Path(staging_name)
    try:
        staging.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        staging.replace(cache_dir / "meta.json")
    finally:
        staging.unlink(missing_ok=True)


def render_template_preview(template_id: str) -> dict[str, Any]:
    """生成（或读取缓存）指定模板的样例预览，返回逐页 base64 PNG。"""
    info, tpl_path = _resolve_template(template_id)
    name = str(info.get("name") or "模板")
    cache_dir = _cache_dir_for(template_id, tpl_path)
    cached = _read_cached(cache_dir, template_id, name)
    if cached is not None:
        return cached

    from app.export import docx as export_docx_mod

    gen, meta = _sample_payload(info)
    with tempfile.TemporaryDirectory(prefix="zhibiao_tpl_preview_") as tmp:
        tmp_dir = Path(tmp)
        docx_path = tmp_dir / "sample.docx"
        export_docx_mod.export_docx(
            gen,
            meta,
            docx_path,
            None,
            template=tpl_path,
            include_pending=False,
            include_toc=False,
        )
        pdf = convert_to_pdf(docx_path, tmp_dir)
        doc = pymupdf.open(str(pdf))
        try:
            page_count = int(doc.page_count)
            shown = min(page_count, PREVIEW_MAX_PAGES)
            cache_dir.mkdir(parents=True, exist_ok=True)
            pages: list[dict[str, Any]] = []
            for i in range(shown):
                pix = doc.load_page(i).get_pixmap(dpi=PREVIEW_DPI)
                png = pix.tobytes("png")
                (cache_dir / f"page-{i + 1}.png").write_bytes(png)
                pages.append(
                    {
                        "page": i + 1,
                        "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
                    }
                )
        finally:
            doc.close()

    meta_out = {
        "page_count": page_count,
        "shown_pages": shown,
        "truncated": page_count > shown,
        "renderer": backend_tag(),
    }
    _write_meta(cache_dir, meta_out)
    _prune_cache()
    return {
        "template_id": template_id,
        "template_name": name,
        "page_count": page_count,
        "shown_pages": shown,
        "truncated": page_count > shown,
        "renderer": backend_tag(),
        "cached": False,
        "pages": pages,
    }