"""企业素材库：文档入库、切块、检索与生成引用。

文本型文档（docx / pdf / txt / md）直接切块；扫描件 PDF 文本层为空时先占位入库，
等用户在列表里手动确认后，对无文本层的页做 OCR 再重建切片（数据出境，默认不发）。
检索默认用本地关键词 + 中文二元组匹配；显式请求语义检索时，才调用 bge-m3
给查询取向量（需允许数据出境且已有向量索引），失败则自动退回关键词。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.models import KnowledgeChunk, KnowledgeDocument
from app.docx_in.reader import FIRST_SECTION_TITLE, read_docx
from app.llm.embed import Embedder, EmbedUnavailable, cosine
from app.services import ocr

DOC_TYPES: dict[str, str] = {
    "qualification": "资质证照",
    "historical_bid": "历史标书",
    "technical_plan": "技术方案",
    "product_manual": "产品手册",
    "after_sales": "售后服务",
    "case": "项目案例",
    "other": "其他",
}

ALLOWED_EXTS = {".pdf", ".docx", ".txt", ".md"}
CHUNK_SIZE = 700
CHUNK_OVERLAP = 80
MAX_CHUNKS = 2000
MAX_UPLOAD_BYTES = 32 * 1024 * 1024
EMBED_BATCH = 16
SEMANTIC_MIN_SCORE = 0.32

_HEADING_RE = re.compile(
    r"^\s*(?:第[一二三四五六七八九十百]+[章节部分篇]|"
    r"[一二三四五六七八九十]+[、.．]|"
    r"（[一二三四五六七八九十]+）|"
    r"\([一二三四五六七八九十]+\)|"
    r"\d+(?:\.\d+){0,3}[、.．\s]|"
    r"#{1,6}\s+)"
)
_MD_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$")


class KnowledgeError(RuntimeError):
    """素材库可读业务错误。"""


class KnowledgeExists(KnowledgeError):
    def __init__(self, existing: KnowledgeDocument) -> None:
        self.existing = existing
        super().__init__(f"这份文件已经在素材库中（{existing.title}）")


class KnowledgeOcrUnavailable(KnowledgeError):
    """没配 OCR 或部署关闭了数据出境。"""


class KnowledgeOcrFailed(KnowledgeError):
    """OCR 调用完成，但没有提取到可切块的文本。"""


@dataclass
class Segment:
    heading: str
    page: int | None
    text: str


def parse_tags(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = re.split(r"[,，、;；\n]+", raw)
    else:
        parts = [str(x) for x in raw]
    out: list[str] = []
    for part in parts:
        tag = part.strip()
        if tag and tag not in out:
            out.append(tag[:30])
    return out[:20]


def doc_type_label(doc_type: str) -> str:
    return DOC_TYPES.get(doc_type, doc_type or "其他")


def _looks_like_heading(line: str) -> bool:
    if not line or len(line) > 60:
        return False
    if line.endswith(("。", "；", ";", "：", ":")):
        return False
    return bool(_HEADING_RE.match(line))


def _segments_from_lines(lines: list[str], page: int | None = None) -> list[Segment]:
    segments: list[Segment] = []
    heading = ""
    buf: list[str] = []

    def flush() -> None:
        text = "\n".join(buf).strip()
        buf.clear()
        if text:
            segments.append(Segment(heading=heading, page=page, text=text))

    for raw in lines:
        line = raw.strip()
        if not line:
            flush()
            continue
        md = _MD_HEADING_RE.match(line)
        if md:
            flush()
            heading = md.group(1).strip()[:120]
            continue
        if _looks_like_heading(line):
            flush()
            heading = line[:120]
            continue
        buf.append(line)
    flush()
    return segments


def _pdf_texts(data: bytes) -> list[str]:
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise KnowledgeError(f"PDF 打不开：{type(exc).__name__}: {exc}") from exc
    try:
        return [page.get_text("text") or "" for page in doc]
    finally:
        doc.close()


def _extract_pdf_pages(data: bytes) -> tuple[list[str], list[Segment]]:
    texts = _pdf_texts(data)
    segments: list[Segment] = []
    for i, text in enumerate(texts, start=1):
        segments.extend(_segments_from_lines(text.splitlines(), page=i))
    return texts, segments


def _extract_pdf(data: bytes) -> list[Segment]:
    return _extract_pdf_pages(data)[1]


def _extract_docx(data: bytes) -> list[Segment]:
    try:
        parsed = read_docx(data)
    except Exception as exc:  # noqa: BLE001
        raise KnowledgeError(f"docx 打不开：{type(exc).__name__}: {exc}") from exc
    segments: list[Segment] = []
    for sec in parsed.sections:
        heading = "" if sec.title == FIRST_SECTION_TITLE else sec.title
        text = (sec.body or "").strip()
        if text:
            segments.append(Segment(heading=heading, page=None, text=text))
        elif sec.title and sec.title != FIRST_SECTION_TITLE:
            # 只有标题没有正文的目录项忽略，不生成空切片
            continue
    return segments


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_text(data: bytes) -> list[Segment]:
    return _segments_from_lines(_decode_text(data).splitlines(), page=None)


def extract_segments(filename: str, data: bytes) -> list[Segment]:
    ext = Path(filename).suffix.lower()
    if ext == ".pdf":
        return _extract_pdf(data)
    if ext == ".docx":
        return _extract_docx(data)
    if ext in (".txt", ".md"):
        return _extract_text(data)
    raise KnowledgeError(f"暂不支持 {ext or '该文件类型'}，请上传 PDF / DOCX / TXT / MD")


def _split_long(text: str, size: int) -> list[str]:
    if len(text) <= size:
        return [text]
    pieces: list[str] = []
    sentences = re.split(r"(?<=[。！？；.!?;])", text)
    buf = ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) > size:
            if buf:
                pieces.append(buf)
                buf = ""
            for i in range(0, len(sentence), size):
                pieces.append(sentence[i : i + size])
            continue
        if buf and len(buf) + len(sentence) > size:
            pieces.append(buf)
            buf = sentence
        else:
            buf = f"{buf}{sentence}"
    if buf:
        pieces.append(buf)
    return pieces


def chunk_segment(segment: Segment, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[dict]:
    text = re.sub(r"[ \t\u3000]+", " ", segment.text.replace("\r\n", "\n"))
    paragraphs = [p.strip() for p in text.split("\n") if p.strip()]
    pieces: list[str] = []
    for paragraph in paragraphs:
        pieces.extend(_split_long(paragraph, chunk_size))

    chunks: list[str] = []
    buf = ""
    for piece in pieces:
        if not buf:
            buf = piece
        elif len(buf) + 1 + len(piece) <= chunk_size:
            buf = f"{buf}\n{piece}"
        else:
            chunks.append(buf)
            tail = buf[-overlap:].strip() if overlap > 0 else ""
            buf = f"{tail}\n{piece}".strip() if tail else piece
    if buf:
        chunks.append(buf)

    return [
        {
            "chunk_index": index,
            "heading": segment.heading,
            "page": segment.page,
            "text": chunk,
            "char_count": len(chunk),
        }
        for index, chunk in enumerate(chunks)
        if chunk.strip()
    ]


def save_document(
    session: Session,
    filename: str,
    data: bytes,
    *,
    title: str = "",
    doc_type: str = "other",
    tags: str | list[str] | None = None,
    expiry_date: str = "",
    cfg: Settings | None = None,
) -> KnowledgeDocument:
    cfg = cfg or get_settings()
    filename = Path(filename or "未命名").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise KnowledgeError("暂只支持 .docx / .pdf / .txt / .md 文档")
    if not data:
        raise KnowledgeError("文件为空")
    if len(data) > MAX_UPLOAD_BYTES:
        raise KnowledgeError("文件超过 32 MB 限制")
    if ext == ".docx" and not data.startswith(b"PK"):
        raise KnowledgeError("这个文件不是有效的 docx")
    if ext == ".pdf" and not data.startswith(b"%PDF"):
        raise KnowledgeError("这个文件不是有效的 PDF")
    if doc_type not in DOC_TYPES:
        raise KnowledgeError(f"未知素材类型：{doc_type}")
    clean_title = (title or "").strip() or Path(filename).stem
    if len(clean_title) > 120:
        raise KnowledgeError("标题不能超过 120 字")

    digest = hashlib.sha256(data).hexdigest()
    existing = session.scalar(select(KnowledgeDocument).where(KnowledgeDocument.sha256 == digest))
    if existing is not None:
        raise KnowledgeExists(existing)

    pdf_texts: list[str] | None = None
    if ext == ".pdf":
        pdf_texts, segments = _extract_pdf_pages(data)
    else:
        segments = extract_segments(filename, data)
    chunk_rows: list[dict] = []
    for segment in segments:
        chunk_rows.extend(chunk_segment(segment))
        if len(chunk_rows) >= MAX_CHUNKS:
            chunk_rows = chunk_rows[:MAX_CHUNKS]
            break
    if not chunk_rows and ext != ".pdf":
        raise KnowledgeError("没有提取到可检索的文本")
    # 扫描件 PDF 没有文本层也先占位入库：页面只提示「扫描件 · 待 OCR」，不自动发第三方

    cfg.ensure_dirs()
    doc_id = uuid4()
    path = cfg.knowledge_dir / f"{doc_id}{ext}"
    path.write_bytes(data)
    scanned_pages = (
        ocr.scanned_pages_in_pdf(
            path, cfg, texts=list(enumerate(pdf_texts, start=1))
        )
        if pdf_texts is not None
        else []
    )

    meta: dict[str, Any] = {
        "pages": len({c["page"] for c in chunk_rows if c["page"] is not None}),
        "segments": len(segments),
        "size": len(data),
        "scanned_pages": scanned_pages,
    }
    if pdf_texts is not None:
        meta["total_pages"] = len(pdf_texts)
        meta["scanned"] = bool(scanned_pages)
    doc = KnowledgeDocument(
        id=doc_id,
        title=clean_title[:120],
        filename=filename[:255],
        doc_type=doc_type,
        sha256=digest,
        file_path=str(path),
        tags=parse_tags(tags),
        expiry_date=(expiry_date or "").strip()[:32],
        enabled=True,
        chunk_count=len(chunk_rows),
        char_count=sum(c["char_count"] for c in chunk_rows),
        meta=meta,
    )
    session.add(doc)
    session.flush()
    for row in chunk_rows:
        session.add(KnowledgeChunk(document_id=doc_id, **row))
    session.flush()
    return doc


def list_documents(session: Session) -> list[KnowledgeDocument]:
    return list(
        session.scalars(
            select(KnowledgeDocument).order_by(KnowledgeDocument.created_at.desc())
        ).all()
    )


def get_document(session: Session, doc_id: UUID) -> KnowledgeDocument | None:
    return session.get(KnowledgeDocument, doc_id)


def get_chunks(session: Session, doc_id: UUID, limit: int = 500) -> list[KnowledgeChunk]:
    return list(
        session.scalars(
            select(KnowledgeChunk)
            .where(KnowledgeChunk.document_id == doc_id)
            .order_by(KnowledgeChunk.chunk_index)
            .limit(limit)
        ).all()
    )


def update_document(
    session: Session,
    doc_id: UUID,
    *,
    title: str | None = None,
    doc_type: str | None = None,
    tags: str | list[str] | None = None,
    expiry_date: str | None = None,
    enabled: bool | None = None,
) -> KnowledgeDocument:
    doc = session.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise KnowledgeError("素材不存在")
    if title is not None:
        clean = title.strip()
        if not clean:
            raise KnowledgeError("标题不能为空")
        if len(clean) > 120:
            raise KnowledgeError("标题不能超过 120 字")
        doc.title = clean
    if doc_type is not None:
        if doc_type not in DOC_TYPES:
            raise KnowledgeError(f"未知素材类型：{doc_type}")
        doc.doc_type = doc_type
    if tags is not None:
        doc.tags = parse_tags(tags)
    if expiry_date is not None:
        doc.expiry_date = expiry_date.strip()[:32]
    if enabled is not None:
        doc.enabled = bool(enabled)
    doc.updated_at = datetime.now().astimezone()
    session.flush()
    return doc


def delete_document(session: Session, doc_id: UUID) -> None:
    doc = session.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise KnowledgeError("素材不存在")
    path = Path(doc.file_path or "")
    session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc_id))
    session.delete(doc)
    session.flush()
    if path.is_file():
        try:
            path.unlink()
        except OSError:
            pass
    # OCR 页文本缓存跟着素材一起清掉
    cache = Path(str(path) + ".ocr.json")
    if cache.is_file():
        try:
            cache.unlink()
        except OSError:
            pass


def _knowledge_ocr_cache(doc: KnowledgeDocument) -> Path:
    return Path(f"{doc.file_path}.ocr.json")


def _chunk_rows_from_segments(segments: list[Segment]) -> list[dict]:
    rows: list[dict] = []
    for segment in segments:
        rows.extend(chunk_segment(segment))
        if len(rows) >= MAX_CHUNKS:
            return rows[:MAX_CHUNKS]
    return rows


def ocr_document(
    session: Session,
    doc_id: UUID,
    cfg: Settings | None = None,
    *,
    allow_ai_egress: bool = False,
) -> dict:
    """对素材 PDF 里的扫描页做 OCR，重建切片并更新元数据（已有向量需要用户重新生成）。"""
    settings = cfg or get_settings()
    doc = session.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise KnowledgeError("素材不存在")
    if Path(doc.filename or "").suffix.lower() != ".pdf":
        raise KnowledgeError("只有 PDF 素材支持扫描件 OCR")
    path = Path(doc.file_path or "")
    if not path.is_file():
        raise KnowledgeError("素材文件已丢失，请重新上传")
    ok, reason = ocr.available(settings)
    if not ok:
        raise KnowledgeOcrUnavailable(reason)
    if not allow_ai_egress:
        raise KnowledgeError("OCR 会把扫描页图片发到第三方，需要显式确认后再发起")

    texts = _pdf_texts(path.read_bytes())
    prev = (doc.meta or {}).get("ocr") or {}
    scanned = ocr.scanned_pages_in_pdf(
        path, settings, texts=list(enumerate(texts, start=1))
    )
    pending = ocr.pending_scanned(scanned, prev)
    limit = max(int(settings.ocr_max_pages), 1)
    targets = pending[:limit]
    skipped = max(len(pending) - len(targets), 0)
    if not targets:
        raise KnowledgeError("未检测到需要 OCR 的扫描页")

    outcome = ocr.recognize(path, targets, settings)
    if not outcome.ok_pages:
        first_error = outcome.failed[0]["error"] if outcome.failed else "模型没有识别出文字"
        raise KnowledgeOcrFailed(f"OCR 没有识别出任何文字：{first_error}")

    summary = outcome.summary(
        targets=targets, skipped=skipped, max_pages=limit, dpi=settings.ocr_render_dpi
    )
    # 缓存合并后重建：多轮 OCR 时前面已经识别过的页不会丢
    cached = ocr.merge_cache(
        _knowledge_ocr_cache(doc), outcome.texts, model=outcome.model, at=summary["at"]
    )
    segments: list[Segment] = []
    for page_no, raw in enumerate(texts, start=1):
        text = cached.get(page_no) or raw
        segments.extend(_segments_from_lines(text.splitlines(), page=page_no))
    chunk_rows = _chunk_rows_from_segments(segments)
    if not chunk_rows:
        raise KnowledgeOcrFailed("OCR 完成但没有提取到可切块的文本")

    session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.id))
    for row in chunk_rows:
        session.add(KnowledgeChunk(document_id=doc.id, **row))
    merged = ocr.merge_summary(prev, summary)
    remaining = ocr.pending_scanned(scanned, merged)
    doc.chunk_count = len(chunk_rows)
    doc.char_count = sum(c["char_count"] for c in chunk_rows)
    doc.meta = {
        **(doc.meta or {}),
        "ocr": merged,
        "scanned": bool(remaining),
        "scanned_pages": remaining,
        "pages": len({c["page"] for c in chunk_rows if c["page"] is not None}),
        "segments": len(segments),
        "total_pages": len(texts),
    }
    doc.updated_at = datetime.now().astimezone()
    session.flush()
    return merged


def embed_document(session: Session, doc_id: UUID, cfg: Settings | None = None) -> int:
    cfg = cfg or get_settings()
    if not cfg.ai_allow_text_egress:
        raise KnowledgeError("部署已禁用数据出境（AI_ALLOW_TEXT_EGRESS=false），不能生成向量索引")
    doc = session.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise KnowledgeError("素材不存在")
    chunks = get_chunks(session, doc_id, limit=MAX_CHUNKS)
    if not chunks:
        raise KnowledgeError("这份素材没有可向量化的切片")
    embedder = Embedder(cfg)
    if not embedder.available:
        raise KnowledgeError("未配置 AI_API_KEY / EMBED_MODEL，无法生成向量索引")
    try:
        for start in range(0, len(chunks), EMBED_BATCH):
            batch = chunks[start : start + EMBED_BATCH]
            vectors = embedder.encode([c.text for c in batch])
            for chunk, vector in zip(batch, vectors):
                chunk.embedding = vector
    except EmbedUnavailable as exc:
        raise KnowledgeError(f"向量服务不可用，已保留关键词检索：{exc}") from exc
    session.flush()
    return len(chunks)


def _query_parts(query: str) -> tuple[list[str], set[str], str]:
    raw = (query or "").lower().strip()
    parts = [p for p in re.split(r"[\s,，。；;、/]+", raw) if p]
    compact = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", raw)
    bigrams = {compact[i : i + 2] for i in range(len(compact) - 1)} if len(compact) >= 2 else set()
    return parts, bigrams, compact


def _keyword_score(query: str, heading: str, text: str) -> tuple[float, float, float]:
    parts, bigrams, compact = _query_parts(query)
    hay = f"{heading}\n{text}".lower()
    compact_hay = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", hay)
    score = 0.0
    if compact and len(compact) >= 2 and compact in compact_hay:
        score += 4.5
    for part in parts:
        if part in hay:
            score += 1.4
    bigram_score = 0.0
    if bigrams:
        hits = sum(1 for bg in bigrams if bg in compact_hay)
        bigram_score = 4.0 * hits / len(bigrams)
    heading_lower = heading.lower()
    heading_hits = sum(1 for part in parts if part in heading_lower) + sum(
        1 for bg in bigrams if bg in heading_lower
    )
    score += bigram_score + min(heading_hits * 0.25, 1.0)
    return score, bigram_score, (1.0 if compact and compact in compact_hay else 0.0)


def _snippet(text: str, query: str, width: int = 180) -> str:
    clean = text.replace("\n", " ").strip()
    if len(clean) <= width * 2:
        return clean
    parts, bigrams, compact = _query_parts(query)
    candidates = [compact, *parts, *sorted(bigrams, key=len, reverse=True)]
    lower = clean.lower()
    for needle in candidates:
        if not needle:
            continue
        idx = lower.find(needle)
        if idx >= 0:
            start = max(0, idx - width)
            end = min(len(clean), idx + len(needle) + width)
            prefix = "…" if start > 0 else ""
            suffix = "…" if end < len(clean) else ""
            return f"{prefix}{clean[start:end]}{suffix}"
    return f"{clean[: width * 2]}…"


def _row_payload(chunk: KnowledgeChunk, doc: KnowledgeDocument) -> dict[str, Any]:
    return {
        "chunk_id": chunk.id,
        "document_id": doc.id,
        "document_title": doc.title,
        "filename": doc.filename,
        "doc_type": doc.doc_type,
        "doc_type_label": doc_type_label(doc.doc_type),
        "tags": list(doc.tags or []),
        "heading": chunk.heading or "",
        "page": chunk.page,
        "text": chunk.text,
    }


_DEMO_MARKERS = ("演示", "样例", "示例", "占位")


def _is_expired(raw: str | None) -> bool:
    text = (raw or "").strip().replace("/", "-")
    if not text:
        return False
    try:
        expires = date.fromisoformat(text[:10])
    except ValueError:
        return False
    return expires < date.today()


def _is_demo_material(doc: KnowledgeDocument) -> bool:
    """演示/样例素材只用于体验检索，不能作为真实标书写作的事实来源。"""
    haystack = " ".join(
        [doc.title or "", doc.filename or "", *(str(t) for t in (doc.tags or []))]
    )
    return any(marker in haystack for marker in _DEMO_MARKERS)


def search(
    session: Session,
    query: str,
    *,
    top_k: int = 5,
    doc_type: str = "",
    semantic: bool = False,
    exclude_demo: bool = False,
    cfg: Settings | None = None,
) -> dict[str, Any]:
    cfg = cfg or get_settings()
    query = (query or "").strip()
    top_k = max(1, min(int(top_k or 5), 20))
    if not query:
        return {
            "query": "",
            "mode": "keyword",
            "semantic_used": False,
            "semantic_note": "",
            "total_scanned": 0,
            "items": [],
        }

    stmt = (
        select(KnowledgeChunk, KnowledgeDocument)
        .join(KnowledgeDocument, KnowledgeDocument.id == KnowledgeChunk.document_id)
        .where(KnowledgeDocument.enabled.is_(True))
    )
    if doc_type:
        stmt = stmt.where(KnowledgeDocument.doc_type == doc_type)
    stmt = stmt.order_by(KnowledgeChunk.document_id, KnowledgeChunk.chunk_index).limit(5000)
    rows = session.execute(stmt).all()
    rows = [(chunk, doc) for chunk, doc in rows if not _is_expired(doc.expiry_date)]
    if exclude_demo:
        rows = [(chunk, doc) for chunk, doc in rows if not _is_demo_material(doc)]

    semantic_used = False
    semantic_note = ""
    query_vector: list[float] | None = None
    if semantic:
        if not cfg.ai_allow_text_egress:
            semantic_note = "部署已禁用数据出境，已使用关键词检索"
        else:
            embedder = Embedder(cfg)
            if not embedder.available:
                semantic_note = "未配置向量服务，已使用关键词检索"
            elif not any(row[0].embedding for row in rows):
                semantic_note = "素材尚未生成向量索引，已使用关键词检索"
            else:
                try:
                    query_vector = embedder.encode([query])[0]
                    semantic_used = True
                except EmbedUnavailable as exc:
                    semantic_note = f"向量服务暂不可用，已使用关键词检索：{exc}"

    scored: list[dict[str, Any]] = []
    for chunk, doc in rows:
        keyword_score, _bigram, _exact = _keyword_score(query, chunk.heading or "", chunk.text)
        semantic_score = 0.0
        if query_vector is not None and chunk.embedding:
            semantic_score = max(0.0, cosine(query_vector, chunk.embedding))
        if semantic_used:
            score = keyword_score + 2.2 * semantic_score
            keep = keyword_score > 0 or semantic_score >= SEMANTIC_MIN_SCORE
        else:
            score = keyword_score
            keep = keyword_score > 0
        if not keep:
            continue
        scored.append(
            {
                **_row_payload(chunk, doc),
                "snippet": _snippet(chunk.text, query),
                "score": round(score, 4),
                "keyword_score": round(keyword_score, 4),
                "semantic_score": round(semantic_score, 4),
            }
        )
    scored.sort(key=lambda x: (x["score"], x["semantic_score"], x["chunk_id"]), reverse=True)
    picked = scored[:top_k]
    for item in picked:
        # 列表展示不必回传整块 700 字原文；保留 snippet + 截断 text，详情页再看全文
        if len(item["text"]) > 900:
            item["text"] = item["text"][:900] + "…"
    mode = "hybrid" if semantic_used else "keyword"
    return {
        "query": query,
        "mode": mode,
        "semantic_used": semantic_used,
        "semantic_note": semantic_note,
        "total_scanned": len(rows),
        "items": picked,
    }


def search_for_generation(
    session: Session, query: str, *, top_k: int = 3, cfg: Settings | None = None
) -> tuple[str, list[dict[str, Any]]]:
    """给写作/扩写生成素材上下文与引用快照；只走本地关键词，不隐式调用第三方。"""
    result = search(
        session, query, top_k=top_k, semantic=False, exclude_demo=True, cfg=cfg
    )
    items = result["items"]
    if not items:
        return "", []
    lines = [
        "【参考素材（仅用于学习表达方式；不得把其中任何公司、项目、业绩、金额、人员当成投标人事实；企业事实只以投标人资料为准）】"
    ]
    citations: list[dict[str, Any]] = []
    for index, item in enumerate(items, start=1):
        location = f"《{item['document_title']}》"
        if item["heading"]:
            location += f" · {item['heading']}"
        if item["page"]:
            location += f" · 第 {item['page']} 页"
        excerpt = item["text"].strip()
        if len(excerpt) > 520:
            excerpt = excerpt[:520] + "…"
        lines.append(f"[素材{index}] {location}\n{excerpt}")
        citations.append(
            {
                "chunk_id": item["chunk_id"],
                "document_id": str(item["document_id"]),
                "title": item["document_title"],
                "filename": item["filename"],
                "heading": item["heading"],
                "page": item["page"],
                "score": item["score"],
            }
        )
    return "\n\n".join(lines), citations


def build_query(title: str, factors: list[str] | None = None, extra: str = "") -> str:
    parts = [title.strip(), *(x.strip() for x in (factors or []) if x.strip())]
    if extra.strip():
        parts.append(extra.strip())
    return "\n".join(p for p in parts if p)