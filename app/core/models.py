"""12 张表的模型定义。字段只按 v0.1 需要来，不提前加列。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Tender(Base):
    __tablename__ = "tenders"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    filename: Mapped[str] = mapped_column(Text)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(Text, default="uploaded")
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # 项目归属：多用户上线前的历史项目为空，管理员可见全部，editor 可见自己的与历史未归属项目。
    owner_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # 非空表示项目在回收站：列表/详情都不再返回，产物文件原样留着，彻底删除时才清盘。
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (UniqueConstraint("tender_id", "page_no", name="uq_pages_tender_page"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    page_no: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")
    tables: Mapped[list[Any]] = mapped_column(JSONB, default=list)


class DocSection(Base):
    __tablename__ = "doc_sections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(Text)
    start_page: Mapped[int] = mapped_column(Integer)
    end_page: Mapped[int] = mapped_column(Integer)
    detect_by: Mapped[str] = mapped_column(Text, default="regex")


class Extraction(Base):
    __tablename__ = "extractions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    module: Mapped[str] = mapped_column(Text)
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    state: Mapped[str] = mapped_column(Text, default="pending")
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TenderFact(Base):
    __tablename__ = "tender_facts"
    __table_args__ = (UniqueConstraint("tender_id", "fact_key", name="uq_facts_tender_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    fact_key: Mapped[str] = mapped_column(Text)
    value: Mapped[str] = mapped_column(Text, default="")
    unit: Mapped[str | None] = mapped_column(Text, nullable=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    state: Mapped[str] = mapped_column(Text, default="ok")


class ScoreItem(Base):
    __tablename__ = "score_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(Text, default="score", server_default="score")  # score | veto | rule
    factor: Mapped[str] = mapped_column(Text)
    standard: Mapped[str] = mapped_column(Text, default="")
    max_score: Mapped[Decimal | None] = mapped_column(Numeric(8, 2), nullable=True)
    mapped_section_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("sections.id"), nullable=True
    )
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)


class RejectItem(Base):
    __tablename__ = "reject_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    clause: Mapped[str] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text, default="evaluation")  # opening | evaluation
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_quote: Mapped[str | None] = mapped_column(Text, nullable=True)


class Section(Base):
    __tablename__ = "sections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    strategy: Mapped[str] = mapped_column(Text, default="llm")
    target_words: Mapped[int] = mapped_column(Integer, default=800)
    body: Mapped[str] = mapped_column(Text, default="")
    source_tag: Mapped[str | None] = mapped_column(Text, nullable=True)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    blocking_issues: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    blocks: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    # 生成/扩写时引用的企业素材快照：[{document_id,title,heading,page,chunk_id}]
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")


class SectionRevision(Base):
    __tablename__ = "section_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    section_id: Mapped[int] = mapped_column(Integer, ForeignKey("sections.id"), index=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str] = mapped_column(Text, default="manual")  # manual | regenerate | restore
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    blocks: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class BidderProfile(Base):
    __tablename__ = "bidder_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_name: Mapped[str] = mapped_column(Text, default="")
    credit_code: Mapped[str] = mapped_column(Text, default="")
    legal_rep: Mapped[str] = mapped_column(Text, default="")
    address: Mapped[str] = mapped_column(Text, default="")
    bank_name: Mapped[str] = mapped_column(Text, default="")
    bank_account: Mapped[str] = mapped_column(Text, default="")
    phone: Mapped[str] = mapped_column(Text, default="")
    email: Mapped[str] = mapped_column(Text, default="")
    # 企业概况
    company_type: Mapped[str] = mapped_column(Text, default="")
    registered_capital: Mapped[str] = mapped_column(Text, default="")
    established_at: Mapped[str] = mapped_column(Text, default="")
    business_scope: Mapped[str] = mapped_column(Text, default="")
    small_enterprise_type: Mapped[str] = mapped_column(Text, default="")
    # 资质证照
    qualification: Mapped[str] = mapped_column(Text, default="")
    qualification_no: Mapped[str] = mapped_column(Text, default="")
    qualification_expiry: Mapped[str] = mapped_column(Text, default="")
    safety_cert_no: Mapped[str] = mapped_column(Text, default="")
    safety_cert_expiry: Mapped[str] = mapped_column(Text, default="")
    iso_cert: Mapped[str] = mapped_column(Text, default="")
    # 账户与授权联系人
    postal_code: Mapped[str] = mapped_column(Text, default="")
    bank_branch_no: Mapped[str] = mapped_column(Text, default="")
    office_address: Mapped[str] = mapped_column(Text, default="")
    authorized_rep: Mapped[str] = mapped_column(Text, default="")
    contact_person: Mapped[str] = mapped_column(Text, default="")
    # 声明函与产品信息（中小企业 / 本国产品 / 成本占比等格式）
    employees: Mapped[str] = mapped_column(Text, default="", server_default="")
    annual_revenue: Mapped[str] = mapped_column(Text, default="", server_default="")
    total_assets: Mapped[str] = mapped_column(Text, default="", server_default="")
    industry: Mapped[str] = mapped_column(Text, default="", server_default="")
    product_name: Mapped[str] = mapped_column(Text, default="", server_default="")
    manufacturer: Mapped[str] = mapped_column(Text, default="", server_default="")
    factory_address: Mapped[str] = mapped_column(Text, default="", server_default="")
    component_cost_ratio: Mapped[str] = mapped_column(Text, default="", server_default="")
    key_component: Mapped[str] = mapped_column(Text, default="", server_default="")
    key_process: Mapped[str] = mapped_column(Text, default="", server_default="")
    product_cost_ratio: Mapped[str] = mapped_column(Text, default="", server_default="")
    # 盖章 / 签字模板图片元数据：[{id,name,kind,file,height_cm,created_at}]
    stamps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Issue(Base):
    __tablename__ = "issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    section_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("sections.id"), nullable=True)
    rule_id: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)  # pass | must_fix | unverifiable
    severity: Mapped[str] = mapped_column(Text, default="major")
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    message: Mapped[str] = mapped_column(Text, default="")
    suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # 聚合型规则逐处的位置：[{section_id, hint}]；单点规则留空。
    locations: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB, nullable=True)


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    tender_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenders.id"), nullable=True, index=True
    )
    kind: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(Text, default="pending")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    locked_by: Mapped[str | None] = mapped_column(Text, nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    stage: Mapped[str] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text, nullable=True)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tender_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True)
    kind: Mapped[str] = mapped_column(Text)  # license | performance | person | other
    filename: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)

class BidDoc(Base):
    """既有标书体检：上传一份别人做好的 docx，用同一套 24 条规则查一遍。

    只存结论与统计，不存原文——原文留在用户机器上，避免把别家标书复制进库。
    """

    __tablename__ = "bid_docs"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    filename: Mapped[str] = mapped_column(Text)
    tender_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenders.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sections: Mapped[int] = mapped_column(Integer, default=0)
    chars: Mapped[int] = mapped_column(Integer, default=0)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    issues: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    """本地账号：不开放自助注册，由初始化引导或管理员创建。"""

    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    username: Mapped[str] = mapped_column(Text, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text)
    display_name: Mapped[str] = mapped_column(Text, default="")
    role: Mapped[str] = mapped_column(Text, default="editor")  # admin | editor | viewer
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UserSession(Base):
    """服务端会话：只存 token 的 SHA-256，登出/停用后可立即失效。"""

    __tablename__ = "user_sessions"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(Text, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    """操作审计：只追加不更新；tender_id 不设外键，项目彻底删除后记录仍保留。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    # 多用户上线后接 users.id；单机阶段为 NULL（展示为 local）。
    actor_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    actor_name: Mapped[str] = mapped_column(Text, default="local")
    action: Mapped[str] = mapped_column(Text, index=True)
    object_type: Mapped[str] = mapped_column(Text, default="")
    object_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    tender_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True, index=True)
    result: Mapped[str] = mapped_column(Text, default="ok")
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class KnowledgeDocument(Base):
    """企业素材库的文档级记录，存原文文件与可检索元数据。"""

    __tablename__ = "knowledge_documents"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(Text)
    filename: Mapped[str] = mapped_column(Text)
    doc_type: Mapped[str] = mapped_column(Text, default="other", index=True)
    sha256: Mapped[str] = mapped_column(Text, unique=True)
    file_path: Mapped[str] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    expiry_date: Mapped[str] = mapped_column(Text, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class KnowledgeChunk(Base):
    """素材切片：检索和生成引用都落到这一层，保留来源页码/章节。"""

    __tablename__ = "knowledge_chunks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("knowledge_documents.id", ondelete="CASCADE"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, default=0)
    heading: Mapped[str] = mapped_column(Text, default="")
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    text: Mapped[str] = mapped_column(Text)
    char_count: Mapped[int] = mapped_column(Integer, default=0)
    embedding: Mapped[list[float] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TenderDocument(Base):
    """项目附件：主招标文件之外的澄清、答疑、更正与图纸说明。

    主招标文件也在这里登记一行（``doc_type=main``），这样附件列表和对账有统一入口；
    老项目没有这一行时按需补建，不批量回填。
    """

    __tablename__ = "tender_documents"
    __table_args__ = (
        UniqueConstraint("tender_id", "sha256", name="uq_tender_documents_sha"),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    tender_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(Text)
    # main | clarification（澄清/更正） | qa（答疑） | attachment（附件/图纸说明）
    doc_type: Mapped[str] = mapped_column(Text, default="clarification", index=True)
    sha256: Mapped[str] = mapped_column(Text)
    pdf_path: Mapped[str] = mapped_column(Text)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    text_chars: Mapped[int] = mapped_column(Integer, default=0)
    # parsed | failed
    status: Mapped[str] = mapped_column(Text, default="parsed")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentPage(Base):
    """附件页文本：与主文件的 ``pages`` 分开存，页码语义是“该文件内第几页”。"""

    __tablename__ = "document_pages"
    __table_args__ = (
        UniqueConstraint("document_id", "page_no", name="uq_document_pages_doc_page"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tender_documents.id", ondelete="CASCADE"), index=True
    )
    page_no: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text, default="")


class DocumentSection(Base):
    """附件章节树：只用于定位来源，不参与主文件大纲生成。"""

    __tablename__ = "document_sections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tender_documents.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    level: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(Text)
    start_page: Mapped[int] = mapped_column(Integer)
    end_page: Mapped[int] = mapped_column(Integer)


class RewriteSuggestion(Base):
    """段落改写建议：先生成预览，用户确认后再写回章节，避免直接覆盖正文。"""

    __tablename__ = "rewrite_suggestions"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    tender_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenders.id"), index=True
    )
    section_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sections.id", ondelete="CASCADE"), index=True
    )
    section_version: Mapped[int] = mapped_column(Integer, default=1)
    block_index: Mapped[int] = mapped_column(Integer, default=0)
    mode: Mapped[str] = mapped_column(Text, default="expand")
    instruction: Mapped[str] = mapped_column(Text, default="")
    original_text: Mapped[str] = mapped_column(Text, default="")
    proposed_text: Mapped[str] = mapped_column(Text, default="")
    citations: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(Text, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
