"""HTTP 出参：与 DB 模型解耦，页面需要什么就给什么。"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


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
    counts: TenderCounts
    can_export: bool = False
    job: JobOut | None = None
    last_export: dict | None = None
    has_template: bool = False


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


class PlaceholdersOut(BaseModel):
    total: int
    items: list[PlaceholderOut]


class QuoteIn(BaseModel):
    total: str = ""
    items: list[str] = []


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
    extra: dict = {}


class BidderProfileOut(BidderProfileIn):
    model_config = ConfigDict(from_attributes=True)

    updated_at: datetime | None = None


class PerformanceItem(BaseModel):
    name: str = ""
    amount: str = ""
    completed_at: str = ""
    proof: str = ""


class PersonItem(BaseModel):
    name: str = ""
    role: str = ""
    cert_no: str = ""
    cert_expiry: str = ""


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


class TechParamsIn(BaseModel):
    items: list[TechParamItem] = []


class TechParamsOut(TechParamsIn):
    stats: dict = {}


class FillApplyItem(BaseModel):
    section_id: int
    block_index: int | None = None
    row: int | None = None
    col: int | None = None
    pattern: str
    occurrence: int = 0
    value: str


class FillIn(BaseModel):
    dry_run: bool = True
    high_only: bool = True
    items: list[FillApplyItem] = []


class FillOut(BaseModel):
    items: list[dict] = []
    applied: int = 0
    sections: int = 0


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


class RunsOut(BaseModel):
    summary: RunSummary
    items: list[RunOut]


class RegenerateOut(BaseModel):
    id: int
    seq: int
    title: str
    strategy: str
    word_count: int
    status: str
    warnings: list[str]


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
