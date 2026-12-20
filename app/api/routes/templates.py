"""公司样式模板库：上传、管理、默认推荐与摘要查看。

所有模板只在本地解析（页面/纸张/边距/字体/页眉页脚），
不会调用外部 AI，也不会把模板内容发到第三方。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.schemas import TemplateUpdateIn
from app.core.db import get_session
from app.export.template_store import (
    MODE_LABELS,
    builtin_template_info,
    create_library_template,
    delete_library_template,
    get_library_template,
    list_library_templates,
    replace_library_template_file,
    update_library_template,
)
from app.services import audit
from app.services.template_preview import render_template_preview

router = APIRouter(prefix="/templates", tags=["templates"])


def _check_name(filename: str) -> str:
    name = (filename or "").strip()
    if "." in name and not name.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="只支持 .docx 模板（.doc 请先用 Word 另存为 .docx）")
    return name


@router.get("")
def list_templates() -> dict:
    items = list_library_templates()
    return {
        "items": items,
        "total": len(items),
        "builtin": builtin_template_info(),
        "modes": [{"value": key, "label": label} for key, label in MODE_LABELS.items()],
    }


@router.post("")
async def create_template(
    file: UploadFile = File(...),
    name: str = Form(""),
    category: str = Form(""),
    bid_mode: str = Form("both"),
    is_default: bool = Form(False),
    session: Session = Depends(get_session),
) -> dict:
    filename = _check_name(file.filename or "")
    data = await file.read()
    try:
        entry = create_library_template(
            filename,
            data,
            name=name,
            category=category,
            bid_mode=bid_mode,
            is_default=is_default,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit.record(
        session,
        "template.library.create",
        object_type="template",
        object_id=entry["id"],
        detail={"name": entry["name"], "bid_mode": entry["bid_mode"], "size": entry["size"]},
    )
    session.commit()
    return entry


@router.get("/{template_id}/preview")
def preview_template(template_id: str) -> dict:
    """生成样例预览：按模板样式导出一份小样，渲染成逐页 PNG（本地缓存）。"""
    try:
        return render_template_preview(template_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.patch("/{template_id}")
def edit_template(
    template_id: str,
    body: TemplateUpdateIn,
    session: Session = Depends(get_session),
) -> dict:
    if get_library_template(template_id) is None:
        raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
    try:
        entry = update_library_template(
            template_id,
            name=body.name,
            category=body.category,
            bid_mode=body.bid_mode,
            is_default=body.is_default,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if entry is None:
        raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
    audit.record(
        session,
        "template.library.update",
        object_type="template",
        object_id=template_id,
        detail={"name": entry["name"], "bid_mode": entry["bid_mode"], "is_default": entry["is_default"]},
    )
    session.commit()
    return entry


@router.post("/{template_id}/file")
async def replace_template_file(
    template_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> dict:
    if get_library_template(template_id) is None:
        raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
    filename = _check_name(file.filename or "")
    data = await file.read()
    try:
        entry = replace_library_template_file(template_id, filename, data)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if entry is None:
        raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
    audit.record(
        session,
        "template.library.replace_file",
        object_type="template",
        object_id=template_id,
        detail={"filename": filename, "size": entry["size"]},
    )
    session.commit()
    return entry


@router.delete("/{template_id}")
def remove_template(template_id: str, session: Session = Depends(get_session)) -> dict:
    if not delete_library_template(template_id):
        raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
    audit.record(
        session,
        "template.library.delete",
        object_type="template",
        object_id=template_id,
    )
    session.commit()
    return {"deleted": True, "id": template_id}