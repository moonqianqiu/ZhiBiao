"""HTTP 出参：与 DB 模型解耦，页面需要什么就给什么。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tender_id: UUID | None
    kind: str
    payload: dict = {}
    status: str
    progress: int
    attempt: int
    error: str | None
    created_at: datetime | None = None


class TenderCounts(BaseModel):
    pages: int = 0
    facts: int = 0
    scores: int = 0
    rejects: int = 0
    sections: int = 0
    issues: int = 0
    must_fix: int = 0
    words: int = 0


class TenderOut(BaseModel):
    id: UUID
    filename: str
    page_count: int
    status: str
    created_at: datetime | None = None
    owner_id: UUID | None = None
    owner_name: str = ""
    bidder_profile_id: int | None = None
    bidder_profile_name: str = ""
    counts: TenderCounts
    can_export: bool = False
    job: JobOut | None = None
    last_export: dict | None = None
    has_template: bool = False
    template_selected: str = "auto"
    template_id: str = ""
    template_name: str = ""
    template_source: str = "builtin"
    template_reason: str = ""
    bid_mode: str = "open"
    workflow: dict | None = None


class TemplateSelectIn(BaseModel):
    template_id: str = "auto"


class TemplateUpdateIn(BaseModel):
    name: str | None = None
    category: str | None = None
    bid_mode: str | None = None
    is_default: bool | None = None


class TemplateCopyIn(BaseModel):
    name: str | None = None


class UploadOut(BaseModel):
    tender: TenderOut
    job: JobOut


class RecycleItem(BaseModel):
    id: UUID
    filename: str
    page_count: int
    deleted_at: datetime | None = None
    size_bytes: int = 0


class RecycleOut(BaseModel):
    items: list[RecycleItem]
    total_bytes: int = 0


class FactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    fact_key: str
    value: str
    unit: str | None
    page: int | None
    state: str
    source_quote: str | None = None


class FactUpdateIn(BaseModel):
    value: str = Field(min_length=1, max_length=500)
    unit: str | None = None
    page: int | None = None
    source_quote: str | None = None


class ScoreOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    seq: int
    kind: str = "score"
    factor: str
    standard: str
    max_score: float | None
    page: int | None


class RejectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    clause: str
    stage: str
    page: int | None
    source_quote: str | None


class SectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    seq: int
    title: str
    strategy: str
    target_words: int
    word_count: int
    body: str = ""
    blocks: list[dict] = []
    citations: list[dict[str, Any]] = []
    version: int = 1


class BlockIn(BaseModel):
    type: str
    text: str | None = None
    rows: list[list[str]] | None = None


class SectionUpdateIn(BaseModel):
    blocks: list[BlockIn]
    version: int
    title: str | None = None


class RevisionOut(BaseModel):
    id: int
    version: int
    source: str
    word_count: int
    created_at: datetime | None
    blocks: list[dict] = []


class PlaceholderOut(BaseModel):
    section_id: int
    seq: int
    title: str
    pattern: str
    location: str
    snippet: str
    count: int = 1
    block_index: int
    row: int | None = None
    col: int | None = None
    version: int = 1
    occurrence: int = 0
    offset: int = 0
    kind: str = "text"
    context: str = ""


class PlaceholderFillIn(BaseModel):
    section_id: int
    version: int
    block_index: int
    pattern: str
    value: str
    row: int | None = None
    col: int | None = None
    occurrence: int = 0
    offset: int | None = None


class PlaceholdersOut(BaseModel):
    total: int
    items: list[PlaceholderOut]


class FillImageOut(BaseModel):
    file: str
    marker: str
    url: str


class QuoteIn(BaseModel):
    total: str = ""
    items: list[str] = []


class AnonymityModeIn(BaseModel):
    mode: str = "auto"


class AnonymityIgnoreIn(BaseModel):
    kind: str
    key: str
    fingerprint: str
    note: str = ""


class AnonymityDuplicateKeyIn(BaseModel):
    key: str
    fingerprint: str


class AnonymityIgnoreDuplicatesIn(BaseModel):
    items: list[AnonymityDuplicateKeyIn] = []
    note: str = ""


class QuoteOut(QuoteIn):
    stats: dict = {}


class BidderProfileIn(BaseModel):
    company_name: str = ""
    credit_code: str = ""
    legal_rep: str = ""
    address: str = ""
    bank_name: str = ""
    bank_account: str = ""
    phone: str = ""
    email: str = ""
    # 企业概况
    company_type: str = ""
    registered_capital: str = ""
    established_at: str = ""
    business_scope: str = ""
    small_enterprise_type: str = ""
    # 资质证照
    qualification: str = ""
    qualification_no: str = ""
    qualification_expiry: str = ""
    safety_cert_no: str = ""
    safety_cert_expiry: str = ""
    iso_cert: str = ""
    # 账户与授权联系人
    postal_code: str = ""
    bank_branch_no: str = ""
    office_address: str = ""
    authorized_rep: str = ""
    contact_person: str = ""
    # 声明函与产品信息
    employees: str = ""
    annual_revenue: str = ""
    total_assets: str = ""
    industry: str = ""
    product_name: str = ""
    manufacturer: str = ""
    factory_address: str = ""
    component_cost_ratio: str = ""
    key_component: str = ""
    key_process: str = ""
    product_cost_ratio: str = ""
    disabled_welfare_unit: str = ""
    # 扩展企业资料
    company_name_en: str = ""
    business_term: str = ""
    registration_authority: str = ""
    company_website: str = ""
    fax: str = ""
    bidder_role: str = ""
    legal_rep_id_no: str = ""
    legal_rep_phone: str = ""
    office_postal_code: str = ""
    qualification_authority: str = ""
    qualification_issue_date: str = ""
    iso_cert_no: str = ""
    iso_cert_expiry: str = ""
    credit_rating: str = ""
    tax_credit_level: str = ""
    social_insurance_count: str = ""
    no_major_violation: str = ""
    bank_address: str = ""
    basic_account_license_no: str = ""
    authorized_rep_title: str = ""
    authorized_rep_phone: str = ""
    authorization_valid_until: str = ""
    contact_department: str = ""
    contact_title: str = ""
    audit_report_note: str = ""
    debt_ratio: str = ""
    bank_credit_line: str = ""
    credit_proof_note: str = ""
    product_brand: str = ""
    product_model: str = ""
    product_origin: str = ""
    executive_standard: str = ""
    production_license_no: str = ""
    inspection_report_no: str = ""
    warranty_period: str = ""
    supply_cycle: str = ""
    capacity_note: str = ""
    local_service_address: str = ""
    local_service_phone: str = ""
    after_sales_count: str = ""
    extra: dict = {}


class StampOut(BaseModel):
    id: str
    name: str = ""
    kind: str = "company_seal"
    file: str = ""
    height_cm: float = 2.4
    created_at: str = ""


class BidderProfileSummary(BaseModel):
    id: int
    name: str = ""
    is_default: bool = False
    company_name: str = ""
    owner_id: UUID | None = None
    owner_name: str = ""
    can_edit: bool = False
    bound_projects: int = 0
    updated_at: datetime | None = None


class BidderProfileCreateIn(BaseModel):
    name: str = ""
    company_name: str = ""
    copy_from: int | None = None


class BidderProfileRenameIn(BaseModel):
    name: str


class BidderProfileOut(BidderProfileIn):
    model_config = ConfigDict(from_attributes=True)

    id: int = 0
    name: str = ""
    is_default: bool = False
    owner_id: UUID | None = None
    owner_name: str = ""
    can_edit: bool = False
    stamps: list[StampOut] = []
    updated_at: datetime | None = None


class PerformanceItem(BaseModel):
    name: str = ""
    amount: str = ""
    completed_at: str = ""
    proof: str = ""
    purchaser: str = ""
    contract_no: str = ""
    signed_at: str = ""
    acceptance_at: str = ""
    subject: str = ""
    is_similar: str = ""
    contact: str = ""


class PersonItem(BaseModel):
    name: str = ""
    role: str = ""
    cert_no: str = ""
    cert_expiry: str = ""
    cert_name: str = ""
    major: str = ""
    title: str = ""
    education: str = ""
    work_years: str = ""
    social_security_months: str = ""
    phone: str = ""


class MaterialsIn(BaseModel):
    performances: list[PerformanceItem] = []
    personnel: list[PersonItem] = []


class MaterialsOut(MaterialsIn):
    rechecked: int = 0
    stats: dict = {}


class TechParamItem(BaseModel):
    item: str = ""
    required: str = ""
    offered: str = ""
    deviation: str = "unknown"
    source: str = ""
    needs_actual_value: bool = False
    product_ref: str = ""


class TechParamsIn(BaseModel):
    items: list[TechParamItem] = []


class TechProductSelectionIn(BaseModel):
    selected_products: list[str] = []


class TechParamsOut(TechParamsIn):
    stats: dict = {}
    warnings: list[str] = []
    section: dict = {}
    auto: dict = {}
    product_options: list[dict] = []
    selected_products: list[str] = []


class FillApplyItem(BaseModel):
    section_id: int
    block_index: int | None = None
    row: int | None = None
    col: int | None = None
    pattern: str
    occurrence: int = 0
    offset: int | None = None
    value: str


class FillIn(BaseModel):
    dry_run: bool = True
    high_only: bool = True
    items: list[FillApplyItem] = []


class FillOut(BaseModel):
    items: list[dict] = []
    applied: int = 0
    sections: int = 0
    skipped: list[str] = []


class IssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule_id: str
    state: str
    severity: str
    page: int | None
    message: str
    suggestion: str | None
    reason: str | None
    section_id: int | None
    locations: list[dict[str, Any]] | None = None


class IssueStats(BaseModel):
    total: int
    pass_: int = 0
    must_fix: int = 0
    unverifiable: int = 0
    can_export: bool = False


class IssuesOut(BaseModel):
    stats: IssueStats
    items: list[IssueOut]


class RerunIn(BaseModel):
    kind: str = "full"


class RunSummary(BaseModel):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    ms: int = 0


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    stage: str
    model: str | None
    prompt_tokens: int
    completion_tokens: int
    ms: int
    error: str | None
    created_at: datetime | None = None


class AuditLogOut(BaseModel):
    id: int
    created_at: datetime
    actor_id: UUID | None = None
    actor_name: str = "local"
    action: str
    object_type: str = ""
    object_id: str | None = None
    tender_id: UUID | None = None
    tender_filename: str = ""
    result: str = "ok"
    detail: dict[str, Any] = {}


class AuditOut(BaseModel):
    items: list[AuditLogOut]
    total: int
    limit: int
    offset: int
    actions: list[str] = []


class KnowledgeDocOut(BaseModel):
    id: UUID
    title: str
    filename: str
    doc_type: str
    doc_type_label: str
    tags: list[str] = []
    expiry_date: str = ""
    enabled: bool = True
    chunk_count: int = 0
    char_count: int = 0
    embedded_chunks: int = 0
    meta: dict[str, Any] = {}
    created_at: datetime | None = None
    updated_at: datetime | None = None


class KnowledgeChunkOut(BaseModel):
    id: int
    chunk_index: int
    heading: str = ""
    page: int | None = None
    text: str
    char_count: int = 0
    has_embedding: bool = False


class KnowledgeDetailOut(KnowledgeDocOut):
    chunks: list[KnowledgeChunkOut] = []


class KnowledgeUpdateIn(BaseModel):
    title: str | None = None
    doc_type: str | None = None
    tags: str | list[str] | None = None
    expiry_date: str | None = None
    enabled: bool | None = None


class KnowledgeSearchIn(BaseModel):
    query: str
    top_k: int = 5
    doc_type: str = ""
    semantic: bool = False


class KnowledgeSearchItem(BaseModel):
    chunk_id: int
    document_id: UUID
    document_title: str
    filename: str
    doc_type: str
    doc_type_label: str
    tags: list[str] = []
    heading: str = ""
    page: int | None = None
    text: str
    snippet: str
    score: float
    keyword_score: float
    semantic_score: float


class KnowledgeSearchOut(BaseModel):
    query: str
    mode: str
    semantic_used: bool = False
    semantic_note: str = ""
    total_scanned: int = 0
    items: list[KnowledgeSearchItem] = []


class KnowledgeTypesOut(BaseModel):
    types: list[dict[str, str]]


class RewriteIn(BaseModel):
    block_index: int
    mode: str = "expand"  # expand | polish | shorten | rewrite
    target_words: int | None = None
    instruction: str = ""
    use_materials: bool = True


class RewriteOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tender_id: UUID
    section_id: int
    section_version: int
    block_index: int
    mode: str
    instruction: str = ""
    original_text: str
    proposed_text: str
    citations: list[dict[str, Any]] = []
    meta: dict[str, Any] = {}
    status: str = "pending"
    created_at: datetime | None = None


class RunsOut(BaseModel):
    summary: RunSummary
    items: list[RunOut]


class BidDocOut(BaseModel):
    """既有标书体检结果。issues 直接透传规则的 RuleResult。"""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    tender_id: UUID | None
    sections: int
    chars: int
    stats: dict[str, Any]
    issues: list[dict[str, Any]]
    created_at: datetime


class UserOut(BaseModel):
    id: UUID
    username: str
    display_name: str
    role: str
    role_label: str = ""
    is_active: bool = True
    created_at: datetime | None = None
    last_login_at: datetime | None = None


class LoginIn(BaseModel):
    username: str
    password: str


class BootstrapIn(BaseModel):
    username: str
    password: str
    display_name: str = ""


class UserCreateIn(BaseModel):
    username: str
    password: str
    display_name: str = ""
    role: str = "editor"


class UserUpdateIn(BaseModel):
    display_name: str | None = None
    role: str | None = None
    is_active: bool | None = None
    password: str | None = None


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str


class AuthStatusOut(BaseModel):
    initialized: bool
    authenticated: bool
    user: UserOut | None = None

class OcrFailedPageOut(BaseModel):
    page: int
    error: str = ""


class OcrInfoOut(BaseModel):
    """一次或多次扫描页 OCR 的落库摘要（tender.meta.ocr / document.meta.ocr）。"""

    at: float | None = None
    model: str = ""
    dpi: int = 0
    targets: int = 0
    max_pages: int = 0
    skipped: int = 0
    elapsed_ms: int = 0
    pages: list[int] = []
    empty: list[int] = []
    failed: list[OcrFailedPageOut] = []


class OcrStatusOut(BaseModel):
    available: bool
    reason: str = ""
    egress_host: str = ""
    total_pages: int = 0
    scanned_pages: list[int] = []
    max_pages: int = 40
    model: str = ""
    ocr: OcrInfoOut | None = None


class OcrIn(BaseModel):
    """OCR 是数据出境：必须显式确认后服务端才发请求。"""

    allow_ai_egress: bool = False


class TenderDocumentOut(BaseModel):
    """项目附件：主招标文件与澄清 / 答疑文件。"""

    id: UUID
    filename: str
    doc_type: str
    doc_type_label: str = ""
    page_count: int = 0
    text_chars: int = 0
    status: str = "parsed"
    size: int = 0
    error: str | None = None
    created_at: datetime | None = None
    scanned_pages: list[int] = []
    ocr: OcrInfoOut | None = None


class DocumentPageOut(BaseModel):
    document_id: UUID
    page_no: int
    page_count: int = 0
    text: str = ""


class ConsistencySourceOut(BaseModel):
    """同一字段在某份附件里的取值与结论。"""

    document_id: UUID | None = None
    document_name: str = ""
    doc_type: str = ""
    doc_type_label: str = ""
    page: int | None = None
    doc_value: str = ""
    state: str = "unverifiable"
    message: str = ""
    quote: str = ""


class ConsistencyItemOut(BaseModel):
    fact_key: str
    label: str
    state: str  # conflict | consistent | unverifiable
    main_value: str = ""
    main_page: int | None = None
    doc_value: str = ""
    document_id: UUID | None = None
    document_name: str = ""
    doc_type: str = ""
    doc_type_label: str = ""
    page: int | None = None
    quote: str = ""
    message: str = ""
    sources: list[ConsistencySourceOut] = []


class ConsistencyDocOut(BaseModel):
    id: UUID
    filename: str
    doc_type: str
    pages: int = 0


class ConsistencyOut(BaseModel):
    summary: dict[str, int] = {}
    items: list[ConsistencyItemOut] = []
    documents: list[ConsistencyDocOut] = []


class AssistFixProposalIn(BaseModel):
    source_type: str = "rule"  # rule | review
    rule_id: str = ""
    finding_id: str = ""
    section_seq: int | None = None
    quote: str = ""
    issue: str = ""
