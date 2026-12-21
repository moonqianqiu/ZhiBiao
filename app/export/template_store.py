"""公司模板：只继承样式，不继承正文。

投标人常有自己的封面、页眉页脚、字体字号要求。这里只做一件事：
把模板 docx 的**样式定义**（Normal / Heading 1–2 的字体字号、纸张与页边距）
带进导出结果，正文一律由智标生成，避免把模板里的示例文字混进成品。

模板库是全局的（data/templates/library），按项目记录所选模板；
解析摘要完全在本地完成，不把模板内容发到外部服务。

不做的部分：模板版式复刻（文本框、图文排版、双栏、节结构）。这类格式
python-docx 无法可靠迁移，硬做只会得到错位的成品，所以明确不支持。
"""

from __future__ import annotations

import io
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from docx import Document
from docx.oxml.ns import qn

from app.config import get_settings

MAX_TEMPLATE_BYTES = 8 * 1024 * 1024
MODE_LABELS = {"open": "明标", "dark": "暗标", "both": "通用"}
MODE_VALUES = set(MODE_LABELS)
_COMPANY_RE = re.compile(r"(公司|集团|有限|股份|事务所|中心)")


# ---------------------------------------------------------------------------
# 旧版：项目专属模板 data/templates/{tender_id}.docx（保留兼容，不再作为主流程）
# ---------------------------------------------------------------------------
def template_path(tender_id: UUID) -> Path:
    return get_settings().template_dir / f"{tender_id}.docx"


def has_template(tender_id: UUID) -> bool:
    return template_path(tender_id).is_file()


def save_template(tender_id: UUID, data: bytes) -> Path:
    """校验后落盘。失败抛 RuntimeError（中文原因，直接给页面看）。"""
    _validate_doc(data)
    path = template_path(tender_id)
    _atomic_write(path, data)
    return path


def delete_template(tender_id: UUID) -> bool:
    path = template_path(tender_id)
    if not path.exists():
        return False
    path.unlink()
    return True


# ---------------------------------------------------------------------------
# 校验与本地解析摘要
# ---------------------------------------------------------------------------
def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _validate_doc(data: bytes) -> Document:
    if not data:
        raise RuntimeError("模板文件是空的")
    if len(data) > MAX_TEMPLATE_BYTES:
        raise RuntimeError(f"模板文件超过 {MAX_TEMPLATE_BYTES // (1024 * 1024)} MB")
    if data[:2] != b"PK":
        raise RuntimeError("不是 docx 文件（docx 是 zip 包；.doc 请先另存为 .docx）")
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - 任何解析失败都是“模板不可用”
        raise RuntimeError(f"模板无法解析：{exc}") from exc
    if not doc.sections:
        raise RuntimeError("模板缺少节设置（纸张与页边距），无法继承样式")
    if len(doc.sections) > 3:
        raise RuntimeError("模板含多个分节（超过 3 节），当前只支持单节模板")
    return doc


def _font_summary(style: Any) -> dict[str, Any]:
    try:
        font = style.font
    except Exception:  # noqa: BLE001
        return {"name": "", "pt": None}
    name = font.name or ""
    if not name:
        try:
            rpr = style.element.rPr
            if rpr is not None and rpr.rFonts is not None:
                name = rpr.rFonts.get(qn("w:eastAsia")) or rpr.rFonts.get(qn("w:ascii")) or ""
        except Exception:  # noqa: BLE001
            name = ""
    size = round(font.size.pt, 1) if font.size else None
    return {"name": name, "pt": size}


def _header_footer_texts(doc: Document) -> tuple[list[str], list[str], bool]:
    header_texts: list[str] = []
    footer_texts: list[str] = []
    has_image = False

    def _collect(container: Any, bucket: list[str]) -> bool:
        found_image = False
        for p in container.paragraphs:
            txt = p.text.strip()
            if txt:
                bucket.append(txt)
        for table in container.tables:
            for row in table.rows:
                for cell in row.cells:
                    txt = cell.text.strip()
                    if txt:
                        bucket.append(txt)
        try:
            xml = container._element.xml
            if "a:blip" in xml or "w:drawing" in xml or "v:imagedata" in xml:
                found_image = True
        except Exception:  # noqa: BLE001
            pass
        return found_image

    for section in doc.sections:
        try:
            if _collect(section.header, header_texts):
                has_image = True
        except Exception:  # noqa: BLE001
            pass
        try:
            if _collect(section.footer, footer_texts):
                has_image = True
        except Exception:  # noqa: BLE001
            pass
    return header_texts, footer_texts, has_image


def _analyze_doc(doc: Document) -> dict[str, Any]:
    sec = doc.sections[-1]
    width = round(sec.page_width.cm, 1) if sec.page_width else 0
    height = round(sec.page_height.cm, 1) if sec.page_height else 0
    is_a4 = abs(width - 21.0) <= 0.3 and abs(height - 29.7) <= 0.3
    margins = {
        "top": round(sec.top_margin.cm, 2) if sec.top_margin else 0,
        "bottom": round(sec.bottom_margin.cm, 2) if sec.bottom_margin else 0,
        "left": round(sec.left_margin.cm, 2) if sec.left_margin else 0,
        "right": round(sec.right_margin.cm, 2) if sec.right_margin else 0,
    }
    styles: dict[str, dict[str, Any]] = {}
    for style_name in ("Normal", "Heading 1", "Heading 2"):
        try:
            styles[style_name] = _font_summary(doc.styles[style_name])
        except Exception:  # noqa: BLE001
            styles[style_name] = {"name": "", "pt": None}

    headers, footers, has_header_footer_image = _header_footer_texts(doc)
    header_text = headers[0][:80] if headers else ""
    footer_text = footers[0][:80] if footers else ""
    identity_hints: list[str] = []
    joined = " ".join(headers + footers)
    if joined and _COMPANY_RE.search(joined):
        identity_hints.append("页眉/页脚含公司名称样式文字")
    if has_header_footer_image or doc.inline_shapes:
        identity_hints.append("模板包含图片或 Logo")
    if not identity_hints:
        identity_hints.append("未在页眉页脚检测到明显公司标识")

    return {
        "page": "A4" if is_a4 else f"{width}×{height} cm",
        "page_width_cm": width,
        "page_height_cm": height,
        "sections": len(doc.sections),
        "margins": margins,
        "fonts": styles,
        "header_text": header_text,
        "footer_text": footer_text,
        "has_header_footer_image": has_header_footer_image,
        "images": len(doc.inline_shapes),
        "tables": len(doc.tables),
        "paragraphs": len(doc.paragraphs),
        "identity_hints": identity_hints,
    }


# ---------------------------------------------------------------------------
# 全局模板库
# ---------------------------------------------------------------------------
def library_root() -> Path:
    root = get_settings().template_dir / "library"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _index_path() -> Path:
    return library_root() / "index.json"


def library_template_path(template_id: str) -> Path:
    return library_root() / f"{template_id}.docx"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _load_index() -> list[dict[str, Any]]:
    path = _index_path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - 损坏的索引不阻塞页面，按空库处理
        return []
    if not isinstance(data, list):
        return []
    return [item for item in data if isinstance(item, dict) and item.get("id")]


def _save_index(items: list[dict[str, Any]]) -> None:
    payload = json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8")
    _atomic_write(_index_path(), payload)


def _normalize_mode(mode: str) -> str:
    value = (mode or "both").strip().lower()
    if value not in MODE_VALUES:
        raise RuntimeError("适用场景只能是明标（open）、暗标（dark）或通用（both）")
    return value


def builtin_template_info() -> dict[str, Any]:
    """系统内置版式的只读摘要：供模板管理页展示，和导出时的兜底版式一致。"""
    from app.export.docx import BODY_FONT, BODY_SIZE, HEAD_FONT

    return {
        "id": "__builtin__",
        "name": "系统内置版式",
        "category": "系统兜底",
        "bid_mode": "both",
        "is_default": False,
        "readonly": True,
        "filename": "",
        "size": 0,
        "created_at": "",
        "updated_at": "",
        "notes": [
            "封面独立分节，不显示页眉页脚",
            "页眉为项目名称 +「投标文件」，页脚为「第 X 页 共 Y 页」",
            "表格使用原生 Word 表格，表头浅灰底并跨页重复",
            "导出时可附带待填清单附录（内部使用）",
        ],
        "summary": {
            "page": "A4",
            "page_width_cm": 21.0,
            "page_height_cm": 29.7,
            "sections": 2,
            "margins": {"top": 2.54, "bottom": 2.54, "left": 3.0, "right": 2.6},
            "fonts": {
                "Normal": {"name": BODY_FONT, "pt": round(BODY_SIZE.pt, 1)},
                "Heading 1": {"name": HEAD_FONT, "pt": 16.0},
                "Heading 2": {"name": HEAD_FONT, "pt": 14.0},
            },
            "header_text": "项目名称 +「投标文件」",
            "footer_text": "第 X 页 共 Y 页",
            "has_header_footer_image": False,
            "images": 0,
            "tables": 0,
            "paragraphs": 0,
            "identity_hints": ["未在页眉页脚检测到明显公司标识"],
        },
    }


def list_library_templates() -> list[dict[str, Any]]:
    items = _load_index()
    # 默认模板排最前；其余按更新时间倒序
    return sorted(
        items,
        key=lambda e: (0 if e.get("is_default") else 1, -_ts(e.get("updated_at"))),
    )


def _ts(value: Any) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except Exception:  # noqa: BLE001
        return 0.0


def get_library_template(template_id: str) -> dict[str, Any] | None:
    for item in _load_index():
        if item.get("id") == template_id:
            return item
    return None


def create_library_template(
    filename: str,
    data: bytes,
    *,
    name: str = "",
    category: str = "",
    bid_mode: str = "both",
    is_default: bool = False,
    owner_id: str = "",
    owner_name: str = "",
) -> dict[str, Any]:
    doc = _validate_doc(data)
    mode = _normalize_mode(bid_mode)
    clean_name = (name or Path(filename or "").stem or "未命名模板").strip()[:60]
    if not clean_name:
        clean_name = "未命名模板"
    template_id = uuid4().hex[:12]
    path = library_template_path(template_id)
    _atomic_write(path, data)

    items = _load_index()
    # 同一个人的第一份模板自动设为默认，方便新建项目直接有推荐
    mine = [e for e in items if str(e.get("owner_id") or "") == owner_id]
    make_default = bool(is_default) or not mine
    if make_default:
        for item in items:
            if str(item.get("owner_id") or "") == owner_id:
                item["is_default"] = False
    now = _now()
    entry = {
        "id": template_id,
        "name": clean_name,
        "category": (category or "").strip()[:30],
        "bid_mode": mode,
        "is_default": make_default,
        "owner_id": owner_id,
        "owner_name": owner_name,
        "filename": (filename or "").strip()[:120] or f"{template_id}.docx",
        "size": len(data),
        "created_at": now,
        "updated_at": now,
        "summary": _analyze_doc(doc),
    }
    items.append(entry)
    _save_index(items)
    return entry


def copy_library_template(
    template_id: str,
    *,
    owner_id: str,
    owner_name: str = "",
    name: str | None = None,
) -> dict[str, Any] | None:
    """复制一份模板归当前用户所有：样式文件独立拷贝，副本可自由修改，不影响原模板。"""
    source = get_library_template(template_id)
    if source is None:
        return None
    src_path = library_template_path(str(source.get("id")))
    if not src_path.is_file():
        raise RuntimeError("原模板文件已丢失，无法复制")
    new_id = uuid4().hex[:12]
    dst_path = library_template_path(new_id)
    _atomic_write(dst_path, src_path.read_bytes())
    items = _load_index()
    now = _now()
    base_name = (name or "").strip() or f"{str(source.get('name') or '模板')}（副本）"
    entry = {
        **source,
        "id": new_id,
        "name": base_name[:60],
        "is_default": False,
        "owner_id": owner_id,
        "owner_name": owner_name,
        "created_at": now,
        "updated_at": now,
    }
    items.append(entry)
    _save_index(items)
    return entry


def update_library_template(
    template_id: str,
    *,
    name: str | None = None,
    category: str | None = None,
    bid_mode: str | None = None,
    is_default: bool | None = None,
) -> dict[str, Any] | None:
    items = _load_index()
    target: dict[str, Any] | None = None
    for item in items:
        if item.get("id") == template_id:
            target = item
            break
    if target is None:
        return None
    if name is not None:
        clean_name = name.strip()[:60]
        if not clean_name:
            raise RuntimeError("模板名称不能为空")
        target["name"] = clean_name
    if category is not None:
        target["category"] = category.strip()[:30]
    if bid_mode is not None:
        target["bid_mode"] = _normalize_mode(bid_mode)
    if is_default is not None:
        if is_default:
            owner_key = str(target.get("owner_id") or "")
            for item in items:
                if item.get("id") != template_id and str(item.get("owner_id") or "") == owner_key:
                    item["is_default"] = False
        target["is_default"] = bool(is_default)
    target["updated_at"] = _now()
    _save_index(items)
    return target


def replace_library_template_file(
    template_id: str, filename: str, data: bytes
) -> dict[str, Any] | None:
    items = _load_index()
    target = None
    for item in items:
        if item.get("id") == template_id:
            target = item
            break
    if target is None:
        return None
    doc = _validate_doc(data)
    path = library_template_path(template_id)
    _atomic_write(path, data)
    target["filename"] = (filename or "").strip()[:120] or target.get("filename") or f"{template_id}.docx"
    target["size"] = len(data)
    target["summary"] = _analyze_doc(doc)
    target["updated_at"] = _now()
    _save_index(items)
    return target


def delete_library_template(template_id: str) -> bool:
    items = _load_index()
    kept = [item for item in items if item.get("id") != template_id]
    if len(kept) == len(items):
        return False
    _save_index(kept)
    library_template_path(template_id).unlink(missing_ok=True)
    return True


# ---------------------------------------------------------------------------
# 项目模板解析：自动推荐 / 手动选择 / 暗标保护 / 旧版兼容
# ---------------------------------------------------------------------------
def _compatible(entry: dict[str, Any], effective_mode: str) -> bool:
    if effective_mode == "dark":
        return entry.get("bid_mode") in ("dark", "both")
    return True


def _effective_bid_mode(session: Any, tender: Any) -> str:
    # 手动模式直接读 meta，避免列表页每个项目都扫一遍全文
    selected = str((tender.meta or {}).get("anonymity_mode") or "auto")
    if selected in ("open", "dark"):
        return selected
    from app.services import anonymity

    try:
        info = anonymity.resolve_mode(session, tender)
        return str(info.get("effective") or "open")
    except Exception:  # noqa: BLE001 - 解析失败时按明标处理，不误挡正常导出
        return "open"


def resolve_project_template(
    session: Any,
    tender: Any,
    *,
    effective_mode: str | None = None,
) -> dict[str, Any]:
    """解析项目最终使用的模板路径与说明。

    meta.template_id 取值：auto（默认）/ builtin / 模板 id；
    旧版项目若存在 data/templates/{tender_id}.docx 且没有新字段，继续沿用。
    """
    meta = tender.meta or {}
    selected = str(meta.get("template_id") or "auto") if "template_id" in meta else "auto"

    if "template_id" not in meta and template_path(tender.id).is_file():
        return {
            "path": template_path(tender.id),
            "id": "",
            "name": "项目专属模板（旧版）",
            "bid_mode": "both",
            "source": "legacy",
            "selected": "legacy",
            "reason": "",
            "effective_bid_mode": effective_mode or _effective_bid_mode(session, tender),
        }

    effective = effective_mode or _effective_bid_mode(session, tender)
    if selected == "builtin":
        return {
            "path": None,
            "id": "",
            "name": "内置版式",
            "bid_mode": "",
            "source": "builtin",
            "selected": "builtin",
            "reason": "已选择内置版式",
            "effective_bid_mode": effective,
        }

    if selected == "legacy":
        path = template_path(tender.id)
        if path.is_file():
            return {
                "path": path,
                "id": "",
                "name": "项目专属模板（旧版）",
                "bid_mode": "both",
                "source": "legacy",
                "selected": "legacy",
                "reason": "",
                "effective_bid_mode": effective,
            }
        return {
            "path": None,
            "id": "",
            "name": "内置版式",
            "bid_mode": "",
            "source": "builtin",
            "selected": "legacy",
            "reason": "旧版项目专属模板已移除，使用内置版式",
            "effective_bid_mode": effective,
        }

    if selected in ("", "auto"):
        entries = _load_index()
        owner_key = str(tender.owner_id or "") if getattr(tender, "owner_id", None) else ""
        mine = [e for e in entries if owner_key and str(e.get("owner_id") or "") == owner_key]
        default = next((e for e in mine if e.get("is_default")), None)
        default = default or next((e for e in entries if e.get("is_default")), None)
        if default is None:
            return {
                "path": None,
                "id": "",
                "name": "内置版式",
                "bid_mode": "",
                "source": "builtin",
                "selected": "auto",
                "reason": "模板库尚未设置默认模板，使用内置版式",
                "effective_bid_mode": effective,
            }
        if not _compatible(default, effective):
            # 默认模板不适用于当前模式（如暗标遇到明标默认模板）：优先从模板库挑兼容模板，
            # 优先本人模板，其次公开模板；暗标模板优先于通用模板，都没有文件可用时才回退内置版式。
            candidates: list[dict[str, Any]] = []
            for entry in entries:
                if entry is default or not _compatible(entry, effective):
                    continue
                if not library_template_path(str(entry.get("id"))).is_file():
                    continue
                candidates.append(entry)
            candidates.sort(
                key=lambda e: (
                    0 if owner_key and str(e.get("owner_id") or "") == owner_key else 1,
                    0 if e.get("bid_mode") == "dark" else 1,
                )
            )
            if candidates:
                picked = candidates[0]
                mode_label = "暗标模板" if picked.get("bid_mode") == "dark" else "通用模板"
                return {
                    "path": library_template_path(str(picked.get("id"))),
                    "id": str(picked.get("id")),
                    "name": str(picked.get("name") or mode_label),
                    "bid_mode": str(picked.get("bid_mode") or "both"),
                    "source": "recommended",
                    "selected": "auto",
                    "reason": f"默认模板不适用于当前模式，已自动推荐兼容的{mode_label}",
                    "effective_bid_mode": effective,
                }
            return {
                "path": None,
                "id": "",
                "name": "内置版式",
                "bid_mode": "",
                "source": "builtin",
                "selected": "auto",
                "reason": "默认模板为明标模板，暗标项目已回退内置版式",
                "effective_bid_mode": effective,
            }
        path = library_template_path(str(default.get("id")))
        if not path.is_file():
            return {
                "path": None,
                "id": "",
                "name": "内置版式",
                "bid_mode": "",
                "source": "builtin",
                "selected": "auto",
                "reason": "默认模板文件缺失，使用内置版式",
                "effective_bid_mode": effective,
            }
        return {
            "path": path,
            "id": str(default.get("id")),
            "name": str(default.get("name") or "默认模板"),
            "bid_mode": str(default.get("bid_mode") or "both"),
            "source": "default",
            "selected": "auto",
            "reason": "按默认模板自动推荐",
            "effective_bid_mode": effective,
        }

    entry = get_library_template(selected)
    if entry is None:
        return {
            "path": None,
            "id": "",
            "name": "内置版式",
            "bid_mode": "",
            "source": "missing",
            "selected": selected,
            "reason": "所选模板已被删除，已回退内置版式",
            "effective_bid_mode": effective,
        }
    if not _compatible(entry, effective):
        return {
            "path": None,
            "id": str(entry.get("id") or ""),
            "name": str(entry.get("name") or "模板"),
            "bid_mode": str(entry.get("bid_mode") or "both"),
            "source": "incompatible",
            "selected": selected,
            "reason": "所选模板不适用于暗标项目，已回退内置版式",
            "effective_bid_mode": effective,
        }
    path = library_template_path(selected)
    if not path.is_file():
        return {
            "path": None,
            "id": "",
            "name": "内置版式",
            "bid_mode": "",
            "source": "missing",
            "selected": selected,
            "reason": "所选模板文件缺失，已回退内置版式",
            "effective_bid_mode": effective,
        }
    return {
        "path": path,
        "id": str(entry.get("id") or ""),
        "name": str(entry.get("name") or "模板"),
        "bid_mode": str(entry.get("bid_mode") or "both"),
        "source": "selected",
        "selected": selected,
        "reason": "已使用手动选择的模板",
        "effective_bid_mode": effective,
    }


def project_template_info(session: Any, tender: Any) -> dict[str, Any]:
    """给接口层用的可序列化摘要（去掉本地 path）。"""
    resolved = resolve_project_template(session, tender)
    return {k: v for k, v in resolved.items() if k != "path"}


def has_project_template(session: Any, tender: Any, *, effective_mode: str | None = None) -> bool:
    return resolve_project_template(session, tender, effective_mode=effective_mode)["path"] is not None