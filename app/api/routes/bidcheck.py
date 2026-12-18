"""既有标书体检：上传 docx → 24 条规则跑一遍 → 列出结论。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import BidDocOut
from app.config import get_settings
from app.core.db import get_session
from app.core.models import BidDoc, Tender
from app.services import audit, auth as auth_service, bidcheck

router = APIRouter(prefix="/bidcheck", tags=["bidcheck"])

MAX_BYTES = 60 * 1024 * 1024
DOCX_MAGIC = b"PK"


@router.post("", response_model=BidDocOut, status_code=201)
async def upload_bid_doc(
    file: UploadFile = File(...),
    tender_id: UUID | None = Form(default=None),
    allow_ai_egress: bool = Form(default=False),
    session: Session = Depends(get_session),
) -> BidDocOut:
    name = file.filename or "未命名.docx"
    if not name.lower().endswith(".docx"):
        raise HTTPException(
            status_code=415,
            detail={"code": "unsupported_format", "message": "只支持 .docx（.doc 请先用 Word 另存为 docx）"},
        )
    data = await file.read()
    if len(data) > MAX_BYTES:
        raise HTTPException(
            status_code=413, detail={"code": "file_too_large", "message": "文件超过 60 MB"}
        )
    if not data.startswith(DOCX_MAGIC):
        raise HTTPException(
            status_code=415, detail={"code": "not_docx", "message": "这个文件不是 docx（看不到 zip 头）"}
        )
    if tender_id is not None:
        tender = session.get(Tender, tender_id)
        if tender is None or tender.deleted_at is not None:
            raise HTTPException(
                status_code=404,
                detail={"code": "tender_not_found", "message": "要对照的招标文件不存在（可能已进回收站）"},
            )
        if not auth_service.can_access_tender(auth_service.current_actor(), tender):
            raise HTTPException(
                status_code=403,
                detail={"code": "forbidden", "message": "无权访问其他人的项目"},
            )
    try:
        row = bidcheck.check(session, name, data, tender_id, allow_ai_egress=allow_ai_egress)
    except Exception as exc:  # noqa: BLE001 - 坏文件要给出可读错误，而不是 500 栈
        raise HTTPException(
            status_code=422,
            detail={"code": "parse_failed", "message": f"读不出这份 docx：{type(exc).__name__}: {exc}"},
        ) from exc
    audit.record(
        session,
        "bidcheck.upload",
        object_type="bid_doc",
        object_id=row.id,
        tender_id=tender_id,
        detail={"filename": name, "bytes": len(data), "sections": row.sections, "allow_ai_egress": allow_ai_egress},
    )
    session.commit()
    return BidDocOut.model_validate(row)


@router.get("", response_model=list[BidDocOut])
def list_bid_docs(session: Session = Depends(get_session)) -> list[BidDocOut]:
    rows = session.scalars(select(BidDoc).order_by(BidDoc.created_at.desc()).limit(50)).all()
    return [BidDocOut.model_validate(r) for r in rows]


@router.get("/capabilities")
def capabilities() -> dict[str, bool | str]:
    """体检页据此决定“语义匹配”勾选项显不显示。

    要同时满足：部署没禁（`AI_ALLOW_TEXT_EGRESS`）+ 配了 key + 配了模型。
    即便这里为 true，用户不勾选也不会把正文发出去。
    """
    cfg = get_settings()
    if not cfg.ai_allow_text_egress:
        return {"semantic": False, "reason": "部署已禁用数据出境（AI_ALLOW_TEXT_EGRESS=false）"}
    if not (cfg.ai_api_key and cfg.embed_model):
        return {"semantic": False, "reason": "未配置 AI_API_KEY，语义匹配不可用"}
    return {"semantic": True, "reason": ""}


@router.get("/{doc_id}", response_model=BidDocOut)
def get_bid_doc(doc_id: UUID, session: Session = Depends(get_session)) -> BidDocOut:
    row = session.get(BidDoc, doc_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "没有这份体检记录"})
    return BidDocOut.model_validate(row)


@router.delete("/{doc_id}", status_code=204)
def delete_bid_doc(doc_id: UUID, session: Session = Depends(get_session)) -> None:
    row = session.get(BidDoc, doc_id)
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "没有这份体检记录"})
    audit.record(
        session,
        "bidcheck.delete",
        object_type="bid_doc",
        object_id=doc_id,
        tender_id=row.tender_id,
        detail={"filename": row.filename},
    )
    session.delete(row)
    session.commit()