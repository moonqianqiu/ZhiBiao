"""公司样式模板库：上传、管理、默认推荐与摘要查看。

所有模板只在本地解析（页面/纸张/边距/字体/页眉页脚），
不会调用外部 AI，也不会把模板内容发到第三方。
模板归属个人：所有人可查看/选用，仅创建者或管理员可改删，非本人想改先复制。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.schemas import TemplateCopyIn, TemplateUpdateIn
from app.core.db import get_session
from app.core.models import User
from app.export.template_store import (
    MODE_LABELS,
    builtin_template_info,
    copy_library_template,
    create_library_template,
    delete_library_template,
    get_library_template,
    list_library_templates,
    replace_library_template_file,
    update_library_template,
)
from app.services import audit, auth as auth_service
from app.services.template_preview import render_template_preview

router = APIRouter(prefix="/templates", tags=["templates"])


def _actor():
    actor = auth_service.current_actor()
    if actor is None:
        raise HTTPException(status_code=401, detail="未登录")
    return actor


def _owner_name(session: Session, actor, owner_id: str, fallback: str = "") -> str:
    if fallback:
        return fallback
    if not owner_id:
        return "历史模板"
    if str(owner_id) == str(actor.id):
        return actor.display_name or actor.username
    try:
        user = session.get(User, owner_id)
    except Exception:  # noqa: BLE001
        user = None
    return (user.display_name or user.username) if user else ""


def _can_edit(actor, entry: dict) -> bool:
    if actor.is_admin:
        return True
    owner_id = str(entry.get("owner_id") or "")
    return bool(owner_id) and owner_id == str(actor.id)


def _decorate(session: Session, entry: dict, actor) -> dict:
    item = dict(entry)
    owner_id = str(item.get("owner_id") or "")
    item["owner_id"] = owner_id
    item["owner_name"] = _owner_name(session, actor, owner_id, str(item.get("owner_name") or ""))
    item["can_edit"] = _can_edit(actor, item)
    return item


def _check_name(filename: str) -> str:
    name = (filename or "").strip()
    if "." in name and not name.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="只支持 .docx 模板（.doc 请先用 Word 另存为 .docx）")
    return name


@router.get("")
def list_templates(session: Session = Depends(get_session)) -> dict:
    actor = _actor()
    items = [_decorate(session, entry, actor) for entry in list_library_templates()]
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
    actor = _actor()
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
            owner_id=str(actor.id),
            owner_name=actor.display_name or actor.username,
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
    return _decorate(session, entry, actor)


@router.post("/{template_id}/copy")
def copy_template(
    template_id: str,
    body: TemplateCopyIn | None = None,
    session: Session = Depends(get_session),
) -> dict:
    actor = _actor()
    if get_library_template(template_id) is None:
        raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
    try:
        entry = copy_library_template(
            template_id,
            owner_id=str(actor.id),
            owner_name=actor.display_name or actor.username,
            name=(body.name if body else None) or None,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if entry is None:
        raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
    audit.record(
        session,
        "template.library.copy",
        object_type="template",
        object_id=entry["id"],
        detail={"source": template_id, "name": entry["name"]},
    )
    session.commit()
    return _decorate(session, entry, actor)


@router.get("/{template_id}/preview")
def preview_template(template_id: str) -> dict:
    """生成样例预览：按模板样式导出一份小样，渲染成逐页 PNG（本地缓存）。"""
    _actor()
    try:
        return render_template_preview(template_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def _get_editable(template_id: str, session: Session, actor) -> dict:
    entry = get_library_template(template_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="模板不存在，可能已被删除")
    if not _can_edit(actor, entry):
        raise HTTPException(status_code=403, detail="只能修改自己创建的模板；他人的模板请先复制为我的模板")
    return entry


@router.patch("/{template_id}")
def edit_template(
    template_id: str,
    body: TemplateUpdateIn,
    session: Session = Depends(get_session),
) -> dict:
    actor = _actor()
    _get_editable(template_id, session, actor)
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
    return _decorate(session, entry, actor)


@router.post("/{template_id}/file")
async def replace_template_file(
    template_id: str,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
) -> dict:
    actor = _actor()
    _get_editable(template_id, session, actor)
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
    return _decorate(session, entry, actor)


@router.delete("/{template_id}")
def remove_template(template_id: str, session: Session = Depends(get_session)) -> dict:
    actor = _actor()
    _get_editable(template_id, session, actor)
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