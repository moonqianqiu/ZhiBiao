"""签章/签字图片：本地保存、正文标记与导出解析。

待填清单里的签字盖章空位支持上传 PNG/JPG 图片。正文和表格单元格里保存一个
短标记 ``[[ZB_IMG:<文件名>]]``，导出 docx 时把标记替换成真正的内嵌图片。
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from uuid import UUID

from app.config import get_settings

MARKER_RE = re.compile(r"\[\[ZB_IMG:([A-Za-z0-9][A-Za-z0-9_.-]{0,120})\]\]")
_SAFE_NAME = re.compile(r"^[a-f0-9]{32}\.(png|jpg)$")
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def image_ext(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    raise ValueError("仅支持 PNG 或 JPG 图片")


def dir_for(tender_id: UUID) -> Path:
    path = get_settings().fill_image_dir / str(tender_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def save(tender_id: UUID, data: bytes) -> str:
    if not data:
        raise ValueError("图片内容为空")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("图片不能超过 5MB")
    ext = image_ext(data)
    filename = f"{uuid.uuid4().hex}{ext}"
    (dir_for(tender_id) / filename).write_bytes(data)
    return filename


def marker(filename: str) -> str:
    return f"[[ZB_IMG:{filename}]]"


def public_url(tender_id: UUID, filename: str) -> str:
    return f"/api/tenders/{tender_id}/fill-images/{filename}"


def resolve_in(base: Path | str | None, filename: str) -> Path | None:
    """只允许读取上传目录下由系统生成的 ``32位hex.png/jpg`` 文件。"""
    if not base:
        return None
    if not _SAFE_NAME.match(filename or ""):
        return None
    root = Path(base)
    path = root / filename
    try:
        if path.resolve().parent != root.resolve() or not path.is_file():
            return None
    except OSError:
        return None
    return path


def resolve(tender_id: UUID, filename: str) -> Path | None:
    base = get_settings().fill_image_dir / str(tender_id)
    return resolve_in(base, filename) if base.is_dir() else None


def split_markers(text: str) -> list[tuple[bool, str]]:
    """把文本拆成 ``(是否图片, 文本或文件名)``，没有标记时返回单个文本段。"""
    text = text or ""
    parts: list[tuple[bool, str]] = []
    pos = 0
    for m in MARKER_RE.finditer(text):
        if m.start() > pos:
            parts.append((False, text[pos : m.start()]))
        parts.append((True, m.group(1)))
        pos = m.end()
    if pos < len(text):
        parts.append((False, text[pos:]))
    return parts or [(False, text)]


def marker_files(text: str) -> list[str]:
    return [m.group(1) for m in MARKER_RE.finditer(text or "")]


def has_marker(text: str) -> bool:
    return bool(MARKER_RE.search(text or ""))


def strip_markers(text: str, replacement: str = "[签章图片]") -> str:
    return MARKER_RE.sub(replacement, text or "")