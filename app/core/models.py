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
    Index,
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
    # 本项目使用的投标人资料；为空的历史项目回退到默认资料（兼容旧数据）。
    bidder_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("bidder_profiles.id", ondelete="SET NULL"), nullable=True, index=True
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
    # 资料名称与归属：所有人可见；仅创建者（或管理员）可修改/删除，副本归复制者。
    name: Mapped[str] = mapped_column(Text, default="", server_default="")
    owner_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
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
    disabled_welfare_unit: Mapped[str] = mapped_column(Text, default="", server_default="")
    # 扩展企业资料（招投标常用）
    company_name_en: Mapped[str] = mapped_column(Text, default="", server_default="")
    business_term: Mapped[str] = mapped_column(Text, default="", server_default="")
    registration_authority: Mapped[str] = mapped_column(Text, default="", server_default="")
    company_website: Mapped[str] = mapped_column(Text, default="", server_default="")
    fax: Mapped[str] = mapped_column(Text, default="", server_default="")
    bidder_role: Mapped[str] = mapped_column(Text, default="", server_default="")
    legal_rep_id_no: Mapped[str] = mapped_column(Text, default="", server_default="")
    legal_rep_phone: Mapped[str] = mapped_column(Text, default="", server_default="")
    office_postal_code: Mapped[str] = mapped_column(Text, default="", server_default="")
    qualification_authority: Mapped[str] = mapped_column(Text, default="", server_default="")
    qualification_issue_date: Mapped[str] = mapped_column(Text, default="", server_default="")
    iso_cert_no: Mapped[str] = mapped_column(Text, default="", server_default="")
    iso_cert_expiry: Mapped[str] = mapped_column(Text, default="", server_default="")
    credit_rating: Mapped[str] = mapped_column(Text, default="", server_default="")
    tax_credit_level: Mapped[str] = mapped_column(Text, default="", server_default="")
    social_insurance_count: Mapped[str] = mapped_column(Text, default="", server_default="")
    no_major_violation: Mapped[str] = mapped_column(Text, default="", server_default="")
    bank_address: Mapped[str] = mapped_column(Text, default="", server_default="")
    basic_account_license_no: Mapped[str] = mapped_column(Text, default="", server_default="")
    authorized_rep_title: Mapped[str] = mapped_column(Text, default="", server_default="")
    authorized_rep_phone: Mapped[str] = mapped_column(Text, default="", server_default="")
    authorization_valid_until: Mapped[str] = mapped_column(Text, default="", server_default="")
    contact_department: Mapped[str] = mapped_column(Text, default="", server_default="")
    contact_title: Mapped[str] = mapped_column(Text, default="", server_default="")
    audit_report_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    debt_ratio: Mapped[str] = mapped_column(Text, default="", server_default="")
    bank_credit_line: Mapped[str] = mapped_column(Text, default="", server_default="")
    credit_proof_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    product_brand: Mapped[str] = mapped_column(Text, default="", server_default="")
    product_model: Mapped[str] = mapped_column(Text, default="", server_default="")
    product_origin: Mapped[str] = mapped_column(Text, default="", server_default="")
    executive_standard: Mapped[str] = mapped_column(Text, default="", server_default="")
    production_license_no: Mapped[str] = mapped_column(Text, default="", server_default="")
    inspection_report_no: Mapped[str] = mapped_column(Text, default="", server_default="")
    warranty_period: Mapped[str] = mapped_column(Text, default="", server_default="")
    supply_cycle: Mapped[str] = mapped_column(Text, default="", server_default="")
    capacity_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    local_service_address: Mapped[str] = mapped_column(Text, default="", server_default="")
    local_service_phone: Mapped[str] = mapped_column(Text, default="", server_default="")
    after_sales_count: Mapped[str] = mapped_column(Text, default="", server_default="")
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


class WorkflowRun(Base):
    """一次 AI 自动写标运行：状态机、阶段、轮次、预算与工作记忆。"""

    __tablename__ = "workflow_runs"
    __table_args__ = (Index("ix_workflow_runs_tender_created", "tender_id", "created_at"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    tender_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    mode: Mapped[str] = mapped_column(Text, default="full")  # full | improve
    status: Mapped[str] = mapped_column(Text, default="queued")
    phase: Mapped[str] = mapped_column(Text, default="preparing")
    iteration: Mapped[int] = mapped_column(Integer, default=0)
    max_iterations: Mapped[int] = mapped_column(Integer, default=3)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    budget: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    summary: Mapped[str] = mapped_column(Text, default="")
    pause_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkflowTask(Base):
    """主控派发给子 Agent / 服务的一个步骤任务。"""

    __tablename__ = "workflow_tasks"
    __table_args__ = (UniqueConstraint("run_id", "task_key", name="uq_workflow_tasks_key"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True
    )
    task_key: Mapped[str] = mapped_column(Text)
    task_type: Mapped[str] = mapped_column(Text)
    section_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    section_seq: Mapped[int] = mapped_column(Integer, default=0)
    iteration: Mapped[int] = mapped_column(Integer, default=0)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(Text, default="pending")
    input_brief: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    summary: Mapped[str] = mapped_column(Text, default="")
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    elapsed_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WorkflowEvent(Base):
    """流程事件流：驱动页面时间线与审计。"""

    __tablename__ = "workflow_events"
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_workflow_events_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    event_type: Mapped[str] = mapped_column(Text)
    level: Mapped[str] = mapped_column(Text, default="info")
    message: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WorkflowInterrupt(Base):
    """需要用户介入后才能继续的中断。"""

    __tablename__ = "workflow_interrupts"
    __table_args__ = (Index("ix_workflow_interrupts_run_status", "run_id", "status"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text, default="")
    message: Mapped[str] = mapped_column(Text, default="")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    options: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(Text, default="open")
    response: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentFinding(Base):
    """独立审查产出的 finding 台账：跨轮去重、可追踪修复状态。"""

    __tablename__ = "agent_findings"
    __table_args__ = (UniqueConstraint("run_id", "fingerprint", name="uq_agent_findings_fp"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True
    )
    tender_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    section_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    section_seq: Mapped[int] = mapped_column(Integer, default=0)
    fingerprint: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(Text, default="medium")
    category: Mapped[str] = mapped_column(Text, default="其他")
    quote: Mapped[str] = mapped_column(Text, default="")
    issue: Mapped[str] = mapped_column(Text, default="")
    suggestion: Mapped[str] = mapped_column(Text, default="")
    evidence_refs: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    source: Mapped[str] = mapped_column(Text, default="review")
    auto_fixable: Mapped[bool] = mapped_column(Boolean, default=False)
    requires_user_input: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(Text, default="open")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    first_seen_iteration: Mapped[int] = mapped_column(Integer, default=0)
    last_seen_iteration: Mapped[int] = mapped_column(Integer, default=0)
    resolved_by_task_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentFixAttempt(Base):
    """一次自动修复尝试：保留补丁、前后版本与验证/回滚状态。"""

    __tablename__ = "agent_fix_attempts"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    finding_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("agent_findings.id", ondelete="CASCADE"), index=True
    )
    task_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    section_id: Mapped[int] = mapped_column(Integer, index=True)
    before_version: Mapped[int] = mapped_column(Integer, default=0)
    after_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    before_revision_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(Text, default="patch")
    diff: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    used_evidence_refs: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(Text, default="applied")
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssistFixProposal(Base):
    """检查页 AI 辅助修复建议：先生成补丁预览，用户确认后写回章节，可回滚。"""

    __tablename__ = "assist_fix_proposals"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    tender_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("tenders.id", ondelete="CASCADE"), index=True
    )
    section_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("sections.id", ondelete="CASCADE"), index=True
    )
    section_version: Mapped[int] = mapped_column(Integer, default=1)
    section_seq: Mapped[int] = mapped_column(Integer, default=0)
    section_title: Mapped[str] = mapped_column(Text, default="")
    source_type: Mapped[str] = mapped_column(Text, default="rule")  # rule | review
    source_key: Mapped[str] = mapped_column(Text, default="")
    rule_id: Mapped[str] = mapped_column(Text, default="")
    severity: Mapped[str] = mapped_column(Text, default="high")
    category: Mapped[str] = mapped_column(Text, default="")
    issue_title: Mapped[str] = mapped_column(Text, default="")
    issue_detail: Mapped[str] = mapped_column(Text, default="")
    issue_suggestion: Mapped[str] = mapped_column(Text, default="")
    quote: Mapped[str] = mapped_column(Text, default="")
    action: Mapped[str] = mapped_column(Text, default="patch")
    summary: Mapped[str] = mapped_column(Text, default="")
    original_body: Mapped[str] = mapped_column(Text, default="")
    proposed_body: Mapped[str] = mapped_column(Text, default="")
    patches: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    used_evidence_refs: Mapped[list[Any]] = mapped_column(JSONB, default=list)
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(Text, default="pending")  # pending | applied | discarded | rolled_back
    before_revision_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    applied_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentMemoryEntry(Base):
    """运行内的轮次摘要与章节摘要，用于历史检索与压缩回取。"""

    __tablename__ = "agent_memory_entries"
    __table_args__ = (Index("ix_agent_memory_run_kind_section", "run_id", "kind", "section_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("workflow_runs.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(Text, default="round_summary")
    section_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    finding_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    iteration: Mapped[int] = mapped_column(Integer, default=0)
    summary_text: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
