"""项目附件：澄清 / 答疑 / 更正文件的入库、解析与清理。

一个招标项目除了主招标文件，常会补发澄清、答疑、更正通知。这里把它们作为独立
文档挂在项目下，各自保存页文本与章节树；主招标文件也登记为一条 ``main`` 记录，
方便列表与跨文件对账统一处理。

附件只做“读进来 + 能定位到页”，不参与主流程的抽取与写作，避免把澄清里的替代表格
混进原有台账。
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.models import DocumentPage, DocumentSection, Page, Tender, TenderDocument
from app.parsing import parse_tender

DOC_TYPE_LABELS: dict[str, str] = {
    "main": "主招标文件",
    "clarification": "澄清 / 更正",
    "qa": "答疑",
    "attachment": "附件 / 图纸说明",
}
DOC_TYPES: tuple[str, ...] = tuple(DOC_TYPE_LABELS)

MAX_DOC_BYTES = 60 * 1024 * 1024


class DocumentError(RuntimeError):
    """附件操作的业务错误，路由层转成 4xx。"""


class DocumentExists(DocumentError):
    def __init__(self, existing: TenderDocument) -> None:
        self.existing = existing
        super().__init__(f"这份文件已经挂在项目下（{existing.filename}）")


class DocumentParseFailed(DocumentError):
    pass


@dataclass
class ParsedDocument:
    page_count: int
    text_chars: int
    warnings: list[str]


def doc_type_label(doc_type: str) -> str:
    return DOC_TYPE_LABELS.get(doc_type, doc_type or "附件")


def document_dir(tender_id: UUID, cfg: Settings | None = None) -> Path:
    settings = cfg or get_settings()
    return settings.upload_dir / "docs" / str(tender_id)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def list_documents(session: Session, tender_id: UUID) -> list[TenderDocument]:
    rows = session.scalars(
        select(TenderDocument).where(TenderDocument.tender_id == tender_id)
    ).all()
    return sorted(rows, key=lambda d: (d.doc_type != "main", d.created_at or d.id))


def _tender_text_chars(session: Session, tender_id: UUID) -> int:
    """主招标文件正文字数：直接汇总解析阶段落库的 pages，不重新读 PDF。"""
    texts = session.scalars(select(Page.text).where(Page.tender_id == tender_id)).all()
    return sum(len((text or "").strip()) for text in texts)


def ensure_main_document(
    session: Session, tender: Tender, cfg: Settings | None = None
) -> TenderDocument | None:
    """把主招标文件登记成一条 ``main`` 记录；文件缺失时返回 None 不建空行。

    历史记录没有正文字数时顺手用 pages 表回填，不用重新解析。
    """
    existing = session.scalar(
        select(TenderDocument).where(
            TenderDocument.tender_id == tender.id, TenderDocument.doc_type == "main"
        )
    )
    if existing is not None:
        if not existing.text_chars:
            chars = _tender_text_chars(session, tender.id)
            if chars:
                existing.text_chars = chars
                session.flush()
        return existing
    pdf = Path(str((tender.meta or {}).get("pdf_path") or ""))
    sha = _file_sha256(pdf)
    if sha is None:
        return None
    doc = TenderDocument(
        tender_id=tender.id,
        filename=tender.filename,
        doc_type="main",
        sha256=sha,
        pdf_path=str(pdf),
        page_count=tender.page_count or 0,
        text_chars=_tender_text_chars(session, tender.id),
        status="parsed" if tender.page_count else "pending",
        meta={"size": pdf.stat().st_size if pdf.is_file() else 0},
    )
    session.add(doc)
    session.flush()
    return doc


def add_document(
    session: Session,
    tender: Tender,
    *,
    filename: str,
    data: bytes,
    doc_type: str = "clarification",
    cfg: Settings | None = None,
) -> TenderDocument:
    """写入文件、解析页文本与章节，返回附件记录；任何失败都不留半条记录。"""
    settings = cfg or get_settings()
    if doc_type not in DOC_TYPE_LABELS or doc_type == "main":
        raise DocumentError("附件类型只能是澄清 / 更正、答疑或附件说明")
    if not filename.lower().endswith(".pdf"):
        raise DocumentError("目前只支持 PDF 附件")
    if not data:
        raise DocumentError("文件为空")
    if len(data) > MAX_DOC_BYTES:
        raise DocumentError("附件超过 60MB")

    sha = _sha256(data)
    duplicate = session.scalar(
        select(TenderDocument).where(
            TenderDocument.tender_id == tender.id, TenderDocument.sha256 == sha
        )
    )
    if duplicate is not None:
        raise DocumentExists(duplicate)

    folder = document_dir(tender.id, settings)
    folder.mkdir(parents=True, exist_ok=True)
    doc_id = uuid4()
    path = folder / f"{doc_id}.pdf"
    path.write_bytes(data)

    try:
        parsed = parse_tender(path, settings, with_tables=False)
    except Exception as exc:  # noqa: BLE001
        path.unlink(missing_ok=True)
        raise DocumentParseFailed(f"解析失败：{type(exc).__name__}: {exc}") from exc

    doc = TenderDocument(
        id=doc_id,
        tender_id=tender.id,
        filename=filename,
        doc_type=doc_type,
        sha256=sha,
        pdf_path=str(path),
        page_count=parsed.page_count,
        text_chars=sum(len(p.text.strip()) for p in parsed.pages),
        status="parsed",
        meta={
            "size": len(data),
            "warnings": parsed.warnings,
            # 文本层太薄基本就是扫描件：不做 OCR，只在界面上提示人工核对
            "scanned": any(w.startswith("scanned_unsupported") for w in parsed.warnings),
        },
    )
    session.add(doc)
    session.flush()

    for page in parsed.pages:
        session.add(DocumentPage(document_id=doc_id, page_no=page.page_no, text=page.text))
    for sec in parsed.sections:
        session.add(
            DocumentSection(
                document_id=doc_id,
                seq=sec.seq,
                level=sec.level,
                title=sec.title,
                start_page=sec.start_page,
                end_page=sec.end_page,
            )
        )
    session.flush()
    return doc


def delete_document(
    session: Session, doc: TenderDocument, cfg: Settings | None = None
) -> None:
    """删除附件记录与文件；主招标文件不允许从这里删。"""
    if doc.doc_type == "main":
        raise DocumentError("主招标文件不能作为附件删除")
    path = Path(doc.pdf_path)
    session.execute(delete(DocumentPage).where(DocumentPage.document_id == doc.id))
    session.execute(delete(DocumentSection).where(DocumentSection.document_id == doc.id))
    session.delete(doc)
    session.flush()
    settings = cfg or get_settings()
    root = settings.upload_dir.resolve()
    if path.is_file() and root in path.resolve().parents:
        path.unlink(missing_ok=True)
    folder = path.parent
    if folder.is_dir() and not any(folder.iterdir()):
        shutil.rmtree(folder, ignore_errors=True)


def document_page_text(session: Session, document_id: UUID, page_no: int) -> str:
    row = session.scalar(
        select(DocumentPage).where(
            DocumentPage.document_id == document_id, DocumentPage.page_no == page_no
        )
    )
    return row.text if row is not None else ""


def document_pages(session: Session, document_id: UUID) -> list[DocumentPage]:
    return list(
        session.scalars(
            select(DocumentPage)
            .where(DocumentPage.document_id == document_id)
            .order_by(DocumentPage.page_no)
        ).all()
    )


def document_sections(session: Session, document_id: UUID) -> list[DocumentSection]:
    return list(
        session.scalars(
            select(DocumentSection)
            .where(DocumentSection.document_id == document_id)
            .order_by(DocumentSection.seq)
        ).all()
    )