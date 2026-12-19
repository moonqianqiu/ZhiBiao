"""项目附件（澄清 / 答疑 / 更正）与跨文件一致性对账。"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.schemas import (
    ConsistencyOut,
    DocumentPageOut,
    TenderDocumentOut,
)
from app.core.db import get_session
from app.core.models import Tender, TenderDocument
from app.services import audit
from app.services import auth as auth_service
from app.services import clarify, documents

router = APIRouter(prefix="/tenders", tags=["documents"])


def _tender(session: Session, tender_id: UUID) -> Tender:
    tender = session.get(Tender, tender_id)
    if tender is None or tender.deleted_at is not None:
        raise HTTPException(status_code=404, detail="招标文件不存在")
    if not auth_service.can_access_tender(auth_service.current_actor(), tender):
        raise HTTPException(
            status_code=403,
            detail={"code": "forbidden", "message": "无权访问其他人的项目"},
        )
    return tender


def _doc_out(doc: TenderDocument) -> TenderDocumentOut:
    meta = doc.meta or {}
    return TenderDocumentOut(
        id=doc.id,
        filename=doc.filename,
        doc_type=doc.doc_type,
        doc_type_label=documents.doc_type_label(doc.doc_type),
        page_count=doc.page_count,
        text_chars=doc.text_chars,
        status=doc.status,
        size=int(meta.get("size") or 0),
        error=doc.error,
        created_at=doc.created_at,
    )


def _doc(session: Session, tender_id: UUID, doc_id: UUID) -> TenderDocument:
    doc = session.get(TenderDocument, doc_id)
    if doc is None or doc.tender_id != tender_id:
        raise HTTPException(status_code=404, detail="附件不存在")
    return doc


@router.get("/{tender_id}/documents", response_model=list[TenderDocumentOut])
def list_documents(
    tender_id: UUID, session: Session = Depends(get_session)
) -> list[TenderDocumentOut]:
    tender = _tender(session, tender_id)
    documents.ensure_main_document(session, tender)
    session.commit()
    return [_doc_out(doc) for doc in documents.list_documents(session, tender_id)]


@router.post("/{tender_id}/documents", response_model=TenderDocumentOut)
async def upload_document(
    tender_id: UUID,
    file: UploadFile = File(...),
    doc_type: str = Form("clarification"),
    session: Session = Depends(get_session),
) -> TenderDocumentOut:
    tender = _tender(session, tender_id)
    filename = file.filename or "未命名.pdf"
    data = await file.read()
    try:
        doc = documents.add_document(
            session, tender, filename=filename, data=data, doc_type=doc_type
        )
    except documents.DocumentExists as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "duplicate", "message": str(exc), "document_id": str(exc.existing.id)},
        ) from exc
    except documents.DocumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    audit.record(
        session,
        "document.upload",
        object_type="document",
        object_id=doc.id,
        tender_id=tender_id,
        detail={
            "filename": filename,
            "doc_type": doc.doc_type,
            "pages": doc.page_count,
            "size": len(data),
        },
    )
    session.commit()
    session.refresh(doc)
    return _doc_out(doc)


@router.delete("/{tender_id}/documents/{doc_id}")
def remove_document(
    tender_id: UUID, doc_id: UUID, session: Session = Depends(get_session)
) -> dict[str, str]:
    tender = _tender(session, tender_id)
    doc = _doc(session, tender_id, doc_id)
    filename = doc.filename
    try:
        documents.delete_document(session, doc)
    except documents.DocumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    audit.record(
        session,
        "document.delete",
        object_type="document",
        object_id=doc_id,
        tender_id=tender.id,
        detail={"filename": filename},
    )
    session.commit()
    return {"status": "ok"}


@router.get("/{tender_id}/documents/{doc_id}/pages/{page_no}", response_model=DocumentPageOut)
def get_document_page(
    tender_id: UUID, doc_id: UUID, page_no: int, session: Session = Depends(get_session)
) -> DocumentPageOut:
    _tender(session, tender_id)
    doc = _doc(session, tender_id, doc_id)
    if page_no < 1 or page_no > max(doc.page_count, 1):
        raise HTTPException(status_code=404, detail="页码超出附件范围")
    return DocumentPageOut(
        document_id=doc.id,
        page_no=page_no,
        page_count=doc.page_count,
        text=documents.document_page_text(session, doc.id, page_no),
    )


@router.get("/{tender_id}/clarify-consistency", response_model=ConsistencyOut)
def clarify_consistency(
    tender_id: UUID, session: Session = Depends(get_session)
) -> ConsistencyOut:
    _tender(session, tender_id)
    return ConsistencyOut.model_validate(clarify.build_consistency(session, tender_id))