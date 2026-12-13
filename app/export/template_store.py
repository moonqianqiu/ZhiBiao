"""公司模板：只继承样式，不继承正文。

投标人常有自己的封面、页眉页脚、字体字号要求。这里只做一件事：
把模板 docx 的**样式定义**（Normal / Heading 1–2 的字体字号、纸张与页边距）
带进导出结果，正文一律由智标生成，避免把模板里的示例文字混进成品。

不做的部分：模板版式复刻（文本框、图文排版、双栏、节结构）。这类格式
python-docx 无法可靠迁移，硬做只会得到错位的成品，所以明确不支持。
"""

from pathlib import Path
from uuid import UUID

from docx import Document

from app.config import get_settings

MAX_TEMPLATE_BYTES = 8 * 1024 * 1024


def template_path(tender_id: UUID) -> Path:
    return get_settings().template_dir / f"{tender_id}.docx"


def has_template(tender_id: UUID) -> bool:
    return template_path(tender_id).is_file()


def save_template(tender_id: UUID, data: bytes) -> Path:
    """校验后落盘。失败抛 RuntimeError（中文原因，直接给页面看）。"""
    if not data:
        raise RuntimeError("模板文件是空的")
    if len(data) > MAX_TEMPLATE_BYTES:
        raise RuntimeError(f"模板文件超过 {MAX_TEMPLATE_BYTES // (1024 * 1024)} MB")
    if data[:2] != b"PK":
        raise RuntimeError("不是 docx 文件（docx 是 zip 包；.doc 请先另存为 .docx）")

    path = template_path(tender_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    try:
        doc = Document(str(tmp))
    except Exception as exc:  # noqa: BLE001 - 任何解析失败都是“模板不可用”
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"模板无法解析：{exc}") from exc

    if not doc.sections:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("模板缺少节设置（纸张与页边距），无法继承样式")
    if len(doc.sections) > 3:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("模板含多个分节（超过 3 节），当前只支持单节模板")

    tmp.replace(path)
    return path


def delete_template(tender_id: UUID) -> bool:
    path = template_path(tender_id)
    if not path.exists():
        return False
    path.unlink()
    return True
