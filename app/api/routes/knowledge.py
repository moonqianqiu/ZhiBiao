"""企业素材库接口：上传、元数据管理、向量化与检索测试。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    KnowledgeChunkOut,
    KnowledgeDetailOut,
    KnowledgeDocOut,
    KnowledgeSearchIn,
    KnowledgeSearchOut,
    KnowledgeTypesOut,
    KnowledgeUpdateIn,
    OcrIn,
)
from app.core.db import get_session
from app.core.models import KnowledgeChunk, KnowledgeDocument
from app.services import audit, knowledge

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def _doc_out(session: Session, doc: KnowledgeDocument) -> KnowledgeDocOut:
    embedded = int(
        session.scalar(
            select(func.count(KnowledgeChunk.id)).where(
                KnowledgeChunk.document_id == doc.id,
                KnowledgeChunk.embedding.is_not(None),
            )
        )
        or 0
    )
    return KnowledgeDocOut(
        id=doc.id,
        title=doc.title,
        filename=doc.filename,
        doc_type=doc.doc_type,
        doc_type_label=knowledge.doc_type_label(doc.doc_type),
        tags=list(doc.tags or []),
        expiry_date=doc.expiry_date or "",
        enabled=doc.enabled,
        chunk_count=doc.chunk_count,
        char_count=doc.char_count,
        embedded_chunks=embedded,
        meta=doc.meta or {},
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


@router.get("", response_model=list[KnowledgeDocOut])
def list_knowledge_documents(session: Session = Depends(get_session)) -> list[KnowledgeDocOut]:
    return [_doc_out(session, doc) for doc in knowledge.list_documents(session)]


@router.get("/types", response_model=KnowledgeTypesOut)
def list_knowledge_types() -> KnowledgeTypesOut:
    return KnowledgeTypesOut(
        types=[{"value": key, "label": label} for key, label in knowledge.DOC_TYPES.items()]
    )


@router.post("", response_model=KnowledgeDocOut, status_code=201)
async def upload_knowledge_document(
    file: UploadFile = File(...),
    title: str = Form(default=""),
    doc_type: str = Form(default="other"),
    tags: str = Form(default=""),
    expiry_date: str = Form(default=""),
    session: Session = Depends(get_session),
) -> KnowledgeDocOut:
    name = file.filename or "未命名"
    data = await file.read()
    try:
        doc = knowledge.save_document(
            session,
            name,
            data,
            title=title,
            doc_type=doc_type,
            tags=tags,
            expiry_date=expiry_date,
        )
    except knowledge.KnowledgeExists as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except knowledge.KnowledgeError as exc:
        session.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        session.rollback()
        raise HTTPException(status_code=422, detail=f"解析素材失败：{type(exc).__name__}: {exc}") from exc
    audit.record(
        session,
        "knowledge.upload",
        object_type="knowledge_document",
        object_id=doc.id,
        detail={
            "filename": doc.filename,
            "title": doc.title,
            "doc_type": doc.doc_type,
            "chunks": doc.chunk_count,
            "chars": doc.char_count,
        },
    )
    session.commit()
    return _doc_out(session, doc)


@router.post("/search", response_model=KnowledgeSearchOut)
def search_knowledge_payload(
    body: KnowledgeSearchIn, session: Session = Depends(get_session)
) -> KnowledgeSearchOut:
    try:
        result = knowledge.search(
            session,
            body.query,
            top_k=body.top_k,
            doc_type=body.doc_type,
            semantic=body.semantic,
        )
    except knowledge.KnowledgeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return KnowledgeSearchOut(**result)


@router.get("/{doc_id}", response_model=KnowledgeDetailOut)
def get_knowledge_document(
    doc_id: UUID, session: Session = Depends(get_session)
) -> KnowledgeDetailOut:
    doc = knowledge.get_document(session, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="素材不存在")
    base = _doc_out(session, doc).model_dump()
    chunks = knowledge.get_chunks(session, doc_id)
    return KnowledgeDetailOut(
        **base,
        chunks=[
            KnowledgeChunkOut(
                id=c.id,
                chunk_index=c.chunk_index,
                heading=c.heading or "",
                page=c.page,
                text=c.text,
                char_count=c.char_count,
                has_embedding=bool(c.embedding),
            )
            for c in chunks
        ],
    )


@router.patch("/{doc_id}", response_model=KnowledgeDocOut)
def update_knowledge_document(
    doc_id: UUID,
    body: KnowledgeUpdateIn,
    session: Session = Depends(get_session),
) -> KnowledgeDocOut:
    try:
        doc = knowledge.update_document(
            session,
            doc_id,
            title=body.title,
            doc_type=body.doc_type,
            tags=body.tags,
            expiry_date=body.expiry_date,
            enabled=body.enabled,
        )
    except knowledge.KnowledgeError as exc:
        session.rollback()
        status = 404 if "不存在" in str(exc) else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    audit.record(
        session,
        "knowledge.update",
        object_type="knowledge_document",
        object_id=doc.id,
        detail={"title": doc.title, "doc_type": doc.doc_type, "enabled": doc.enabled},
    )
    session.commit()
    return _doc_out(session, doc)


@router.delete("/{doc_id}")
def delete_knowledge_document(
    doc_id: UUID, session: Session = Depends(get_session)
) -> dict:
    doc = knowledge.get_document(session, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="素材不存在")
    title = doc.title
    try:
        knowledge.delete_document(session, doc_id)
    except knowledge.KnowledgeError as exc:
        session.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit.record(
        session,
        "knowledge.delete",
        object_type="knowledge_document",
        object_id=doc_id,
        detail={"title": title},
    )
    session.commit()
    return {"deleted": True}


@router.post("/{doc_id}/embed")
def embed_knowledge_document(
    doc_id: UUID, session: Session = Depends(get_session)
) -> dict:
    try:
        count = knowledge.embed_document(session, doc_id)
    except knowledge.KnowledgeError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    audit.record(
        session,
        "knowledge.embed",
        object_type="knowledge_document",
        object_id=doc_id,
        detail={"chunks": count},
    )
    session.commit()
    return {"embedded": count}


@router.post("/{doc_id}/ocr", response_model=KnowledgeDocOut)
def ocr_knowledge_document(
    doc_id: UUID, body: OcrIn, session: Session = Depends(get_session)
) -> KnowledgeDocOut:
    """对素材 PDF 的扫描页做 OCR 并重建切片（同步返回，已有向量需另行重建）。"""
    if not body.allow_ai_egress:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "egress_not_allowed",
                "message": "OCR 会把扫描页图片发到第三方，需要显式确认后再发起",
            },
        )
    try:
        summary = knowledge.ocr_document(session, doc_id, allow_ai_egress=True)
    except knowledge.KnowledgeOcrUnavailable as exc:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "ocr_unavailable", "message": f"OCR 不可用：{exc}"},
        ) from exc
    except knowledge.KnowledgeOcrFailed as exc:
        session.rollback()
        raise HTTPException(
            status_code=422, detail={"code": "ocr_failed", "message": str(exc)}
        ) from exc
    except knowledge.KnowledgeError as exc:
        session.rollback()
        status = 404 if "不存在" in str(exc) else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    doc = knowledge.get_document(session, doc_id)
    audit.record(
        session,
        "knowledge.ocr",
        object_type="knowledge_document",
        object_id=doc_id,
        detail={
            "pages": summary.get("pages") or [],
            "empty": summary.get("empty") or [],
            "failed": summary.get("failed") or [],
            "skipped": int(summary.get("skipped") or 0),
            "model": summary.get("model") or "",
            "allow_ai_egress": True,
        },
    )
    session.commit()
    return _doc_out(session, doc)