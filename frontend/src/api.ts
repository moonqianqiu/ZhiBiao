export interface Job {
  id: string;
  tender_id: string | null;
  kind: string;
  payload?: Record<string, number | string>;
  status: "pending" | "running" | "done" | "failed" | string;
  progress: number;
  attempt: number;
  error: string | null;
}

export interface TenderCounts {
  pages: number;
  facts: number;
  scores: number;
  rejects: number;
  sections: number;
  issues: number;
  must_fix: number;
  words: number;
}

export interface ExportRecord {
  at?: string;
  file?: string;
  filename?: string;
  toc?: boolean;
  verify?: boolean;
  size?: number;
}

export interface WorkflowMeta {
  run_id: string;
  mode: string;
  status: string;
  phase: string;
  iteration: number;
  max_iterations: number;
  summary: string;
  pause_reason: string | null;
  open_findings: number;
  needs_user: number;
  tasks_total: number;
  tasks_done: number;
  interrupt_id: string | null;
  updated_at: string | null;
}

export interface Tender {
  id: string;
  filename: string;
  page_count: number;
  status: string;
  created_at: string | null;
  owner_id?: string | null;
  owner_name?: string;
  counts: TenderCounts;
  can_export: boolean;
  job: Job | null;
  last_export?: ExportRecord | null;
  has_template?: boolean;
  workflow?: WorkflowMeta | null;
}

export interface OcrFailedPage {
  page: number;
  error: string;
}

export interface OcrInfo {
  at: number | null;
  model: string;
  dpi: number;
  targets: number;
  max_pages: number;
  skipped: number;
  elapsed_ms: number;
  pages: number[];
  empty: number[];
  failed: OcrFailedPage[];
}

export interface OcrStatus {
  available: boolean;
  reason: string;
  egress_host: string;
  total_pages: number;
  scanned_pages: number[];
  max_pages: number;
  model: string;
  ocr: OcrInfo | null;
}

export interface OcrCapabilities {
  available: boolean;
  reason: string;
  egress_host: string;
  max_pages: number;
  model: string;
}

export interface Fact {
  fact_key: string;
  value: string;
  unit: string | null;
  page: number | null;
  state: string;
  source_quote?: string | null;
}

export interface Score {
  seq: number;
  kind: "score" | "veto" | "rule";
  factor: string;
  standard: string;
  max_score: number | null;
  page: number | null;
}

export interface Reject {
  id: number;
  clause: string;
  stage: "opening" | "evaluation" | string;
  page: number | null;
  source_quote: string | null;
}

export interface SelfCheckItem {
  page: number;
  quote: string;
  value: string;
}

export interface SelfCheckFinding {
  key: string;
  title: string;
  kind: string;
  items: SelfCheckItem[];
  note: string;
}

export interface SelfCheckReport {
  findings: SelfCheckFinding[];
  checked_pages: number;
  hits: Record<string, number>;
}

export interface BidDocIssue {
  rule_id: string;
  state: "pass" | "must_fix" | "unverifiable" | string;
  severity: string;
  message: string;
  suggestion?: string | null;
  reason?: string | null;
  page?: number | null;
  /** 这一条落在标书的哪几页（体检时渲染 PDF 得到，拿不到就没有） */
  bid_pages?: number[];
}

export interface BidDocSectionPage {
  seq: number;
  title: string;
  page: number | null;
}

export interface BidDoc {
  id: string;
  filename: string;
  tender_id: string | null;
  sections: number;
  chars: number;
  stats: Record<string, number | boolean | string | string[] | AnonymityReport>;
  issues: BidDocIssue[];
  created_at: string;
}

export type Block =
  | { type: "text"; text: string }
  | { type: "table"; rows: string[][] };

export interface Section {
  id: number;
  seq: number;
  title: string;
  strategy: string;
  target_words: number;
  word_count: number;
  body: string;
  blocks: Block[];
  version: number;
  citations?: Array<{
    chunk_id?: number;
    document_id?: string;
    title?: string;
    filename?: string;
    heading?: string;
    page?: number | null;
    score?: number;
  }>;
}

export interface Revision {
  id: number;
  version: number;
  source: string;
  word_count: number;
  created_at: string | null;
  blocks: Block[];
}

export interface Placeholder {
  section_id: number;
  seq: number;
  title: string;
  pattern: string;
  location: string;
  snippet: string;
  count: number;
  block_index: number;
  row: number | null;
  col: number | null;
  version: number;
  /** 同一段里相同 pattern 的第几处（0 起） */
  occurrence: number;
  /** 占位符在段落/单元格文本里的起始下标，用于稳定定位 */
  offset: number;
  /** text | sign | date */
  kind: "text" | "sign" | "date" | string;
  /** 占位符所在段落/单元格的完整文本 */
  context: string;
}

export interface Quote {
  total: string;
  items: string[];
  stats?: Record<string, number>;
}

export interface PerformanceItem {
  name: string;
  amount: string;
  completed_at: string;
  proof: string;
}

export interface PersonItem {
  name: string;
  role: string;
  cert_no: string;
  cert_expiry: string;
}

export interface Materials {
  performances: PerformanceItem[];
  personnel: PersonItem[];
  rechecked?: number;
  stats?: Record<string, number>;
}

export interface TechParamItem {
  item: string;
  required: string;
  offered: string;
  deviation: string;
}

export interface TechParams {
  items: TechParamItem[];
  stats?: Record<string, number>;
}

export interface Stamp {
  id: string;
  name: string;
  kind: "company_seal" | "legal_rep_seal" | "authorized_sign" | "other" | string;
  file: string;
  height_cm: number;
  created_at: string;
}

export interface BidderProfile {
  company_name: string;
  credit_code: string;
  legal_rep: string;
  address: string;
  bank_name: string;
  bank_account: string;
  phone: string;
  email: string;
  company_type: string;
  registered_capital: string;
  established_at: string;
  business_scope: string;
  small_enterprise_type: string;
  qualification: string;
  qualification_no: string;
  qualification_expiry: string;
  safety_cert_no: string;
  safety_cert_expiry: string;
  iso_cert: string;
  postal_code: string;
  bank_branch_no: string;
  office_address: string;
  authorized_rep: string;
  contact_person: string;
  employees: string;
  annual_revenue: string;
  total_assets: string;
  industry: string;
  product_name: string;
  manufacturer: string;
  factory_address: string;
  component_cost_ratio: string;
  key_component: string;
  key_process: string;
  product_cost_ratio: string;
  stamps: Stamp[];
  extra: Record<string, unknown>;
  updated_at?: string | null;
}

export interface FillSuggestion extends Placeholder {
  block_index: number;
  row: number | null;
  col: number | null;
  field: string;
  field_label: string;
  keyword: string;
  value: string;
  confidence: string;
  source: string;
  source_label: string;
  note: string;
}

export interface FillApplyItem {
  section_id: number;
  block_index: number | null;
  row: number | null;
  col: number | null;
  pattern: string;
  occurrence: number;
  offset?: number | null;
  value: string;
}

export interface FillResult {
  items: FillSuggestion[];
  applied: number;
  sections: number;
  skipped?: string[];
}

export interface IssueLocation {
  section_id: number | null;
  hint: string;
}

export interface Issue {
  id: number;
  rule_id: string;
  state: "pass" | "must_fix" | "unverifiable" | string;
  severity: string;
  page: number | null;
  message: string;
  suggestion: string | null;
  reason: string | null;
  section_id: number | null;
  locations: IssueLocation[] | null;
}

export interface IssueReport {
  stats: {
    total: number;
    pass_: number;
    must_fix: number;
    unverifiable: number;
    can_export: boolean;
  };
  items: Issue[];
}

export interface ReviewFinding {
  severity: "high" | "medium" | "low" | string;
  category: string;
  section_seq: number;
  quote: string;
  issue: string;
  suggestion: string;
}

export interface ReviewReport {
  at: string | null;
  model: string | null;
  stale: boolean;
  stale_reason: string | null;
  stats: {
    total: number;
    high: number;
    medium: number;
    low: number;
    sections: number;
    batches: number;
    chars: number;
  } | null;
  findings: ReviewFinding[];
}

export interface RunSummary {
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  ms: number;
}

export interface Runs {
  summary: RunSummary;
  items: Array<{
    id: number;
    stage: string;
    model: string | null;
    prompt_tokens: number;
    completion_tokens: number;
    ms: number;
    error: string | null;
  }>;
}

export interface RegenerateResult {
  id: number;
  seq: number;
  title: string;
  strategy: string;
  word_count: number;
  status: string;
  warnings: string[];
}

export interface RecycleItem {
  id: string;
  filename: string;
  page_count: number;
  deleted_at: string | null;
  size_bytes: number;
}

export interface UsageBucket {
  calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  tokens: number;
  ms: number;
  errors: number;
}

export interface UsageDaily extends UsageBucket {
  date: string;
}

export interface UsageDashboard {
  days: number;
  totals: UsageBucket;
  daily: UsageDaily[];
  by_model: Array<UsageBucket & { model: string }>;
  by_stage: Array<UsageBucket & { stage: string }>;
  by_tender: Array<UsageBucket & { tender_id: string; filename: string }>;
  by_user: Array<UsageBucket & { user_id: string | null; username: string; display_name: string }>;
}

export interface User {
  id: string;
  username: string;
  display_name: string;
  role: "admin" | "editor" | "viewer";
  role_label: string;
  is_active: boolean;
  created_at: string | null;
  last_login_at: string | null;
}

export interface AuthStatus {
  initialized: boolean;
  authenticated: boolean;
  user: User | null;
}

export interface AuditLog {
  id: number;
  created_at: string;
  actor_id: string | null;
  actor_name: string;
  action: string;
  object_type: string;
  object_id: string | null;
  tender_id: string | null;
  tender_filename: string;
  result: string;
  detail: Record<string, unknown>;
}

export interface AuditResult {
  items: AuditLog[];
  total: number;
  limit: number;
  offset: number;
  actions: string[];
}

export interface KnowledgeDoc {
  id: string;
  title: string;
  filename: string;
  doc_type: string;
  doc_type_label: string;
  tags: string[];
  expiry_date: string;
  enabled: boolean;
  chunk_count: number;
  char_count: number;
  embedded_chunks: number;
  meta: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
}

export interface KnowledgeChunk {
  id: number;
  chunk_index: number;
  heading: string;
  page: number | null;
  text: string;
  char_count: number;
  has_embedding: boolean;
}

export interface KnowledgeDetail extends KnowledgeDoc {
  chunks: KnowledgeChunk[];
}

export interface KnowledgeSearchItem {
  chunk_id: number;
  document_id: string;
  document_title: string;
  filename: string;
  doc_type: string;
  doc_type_label: string;
  tags: string[];
  heading: string;
  page: number | null;
  text: string;
  snippet: string;
  score: number;
  keyword_score: number;
  semantic_score: number;
}

export interface KnowledgeSearchResult {
  query: string;
  mode: string;
  semantic_used: boolean;
  semantic_note: string;
  total_scanned: number;
  items: KnowledgeSearchItem[];
}

export interface RewriteSuggestion {
  id: string;
  tender_id: string;
  section_id: number;
  section_version: number;
  block_index: number;
  mode: string;
  instruction: string;
  original_text: string;
  proposed_text: string;
  citations: Array<{
    chunk_id: number;
    document_id: string;
    title: string;
    filename?: string;
    heading?: string;
    page?: number | null;
    score?: number;
  }>;
  meta: Record<string, unknown>;
  status: string;
  created_at: string | null;
}

export interface RecycleBin {
  items: RecycleItem[];
  total_bytes: number;
}

export interface AnonymityLocation {
  where: string;
  snippet: string;
}

export interface AnonymityItem {
  key: string;
  label: string;
  risk: "high" | "medium" | "low" | "pass" | string;
  count: number;
  message: string;
  suggestion: string;
  locations: AnonymityLocation[];
}

export interface DuplicateGroup {
  kind: "exact" | "similar" | string;
  similarity: number;
  count: number;
  preview: string;
  locations: AnonymityLocation[];
}

export interface AnonymityReport {
  items: AnonymityItem[];
  duplicates: DuplicateGroup[];
  stats: {
    high: number;
    medium: number;
    low: number;
    pass: number;
    duplicate_groups: number;
    paragraphs: number;
    truncated: boolean;
  };
  meta: {
    company_names_checked?: string[];
    comment_count?: number;
    revision_count?: number;
    [key: string]: unknown;
  };
  error?: string;
}

export interface MatrixRelatedRule {
  rule_id: string;
  state: string;
  message: string;
  suggestion: string;
  reason: string;
  section_id: number | null;
  page: number | null;
}

export interface MatrixSection {
  section_id: number;
  seq: number;
  title: string;
  word_count: number;
  coverage: number;
}

export interface ScoreMatrixItem {
  seq: number;
  factor: string;
  standard: string;
  max_score: number | null;
  page: number | null;
  status: "responded" | "partial" | "must_fix" | "unverifiable" | "not_required" | string;
  status_label: string;
  reason: string;
  coverage: number;
  matched_keywords: string[];
  keywords: string[];
  sections: MatrixSection[];
  primary_section_id: number | null;
  primary_section_seq: number | null;
  primary_section_title: string;
  related_rules: MatrixRelatedRule[];
}

export interface ScoreMatrix {
  items: ScoreMatrixItem[];
  stats: {
    total: number;
    required: number;
    responded: number;
    partial: number;
    must_fix: number;
    unverifiable: number;
    not_required: number;
    score_total: number;
    missing_score: number;
    responded_value: number;
    partial_value: number;
    coverage_rate: number;
    value_coverage: number;
    hundred_scale_ok: boolean | null;
    error?: string;
  };
  status_labels: Record<string, string>;
}

export interface DecisionRisk {
  level: "high" | "medium" | "low" | string;
  source: string;
  kind: string;
  title: string;
  detail: string;
  page: number | null;
  section_id: number | null;
  hint: string;
}

export interface DecisionSheet {
  tender: { id: string; filename: string; page_count: number; status: string };
  generated_at: string;
  verdict: string;
  export: { can_export: boolean; blockers: number };
  three_state: { total: number; pass: number; must_fix: number; unverifiable: number };
  countdown: {
    deadline: string;
    parsed: boolean;
    expired: boolean;
    days: number | null;
    hours: number | null;
    minutes: number | null;
    total_hours: number | null;
    urgent: boolean;
    note: string;
  };
  facts: Array<{
    key: string;
    label: string;
    value: string;
    page: number | null;
    state: string;
    source_quote: string;
  }>;
  redlines: {
    total: number;
    opening: number;
    evaluation: number;
    items: Array<{
      id: number;
      clause: string;
      stage: string;
      stage_label: string;
      page: number | null;
      source_quote: string;
    }>;
  };
  score_matrix: {
    stats: ScoreMatrix["stats"];
    unresolved: Array<{
      seq: number;
      factor: string;
      standard: string;
      max_score: number | null;
      page: number | null;
      status: string;
      status_label: string;
      reason: string;
      primary_section_id: number | null;
      primary_section_seq: number | null;
      primary_section_title: string;
    }>;
    resolved_rate: number;
  };
  selfcheck: { findings: number; checked_pages: number };
  anonymity: {
    stats: Record<string, number>;
    items: Array<{
      key: string;
      label: string;
      risk: string;
      count: number;
      message: string;
    }>;
    duplicate_groups: number;
    error?: string | null;
  };
  risks: DecisionRisk[];
  risk_counts: { high: number; medium: number; low: number };
  ai: {
    sections_total: number;
    heading_sections: number;
    model_sections: number;
    template_sections: number;
    quoted_sections: number;
    placeholder_sections: number;
    cited_sections: number;
    citations: number;
    review: {
      present: boolean;
      stale: boolean;
      stale_reason: string | null;
      at: string | null;
      model: string | null;
      total: number;
      high: number;
      medium: number;
      low: number;
    };
  };
  clarifications: {
    attachments: number;
    conflicts: number;
    consistent: number;
    unverifiable: number;
    items: Array<{
      label: string;
      main_value: string;
      doc_value: string;
      document_name: string;
      page: number | null;
      main_page: number | null;
      message: string;
    }>;
    error?: string | null;
  };
}

export interface PageContent {
  page_no: number;
  text: string;
  tables: unknown[];
}

export interface WorkflowCounts {
  open: number;
  fixing: number;
  fixed_candidate: number;
  verified: number;
  fixed: number;
  needs_user: number;
  accepted: number;
  wont_fix: number;
  other: number;
  high_open: number;
  medium_open: number;
  low_open: number;
  total: number;
  blocking: number;
}

export interface WorkflowTaskCounts {
  total: number;
  pending: number;
  running: number;
  done: number;
  failed: number;
  skipped: number;
  needs_user: number;
}

export interface WorkflowInterrupt {
  id: string;
  kind: string;
  title: string;
  message: string;
  payload: Record<string, unknown>;
  options: Array<{ action: string; label: string }>;
  created_at: string | null;
}

export interface WorkflowTask {
  id: string;
  task_type: string;
  section_id: number | null;
  section_seq: number;
  iteration: number;
  attempt: number;
  status: string;
  summary: string;
  error: string | null;
  prompt_tokens: number;
  completion_tokens: number;
  elapsed_ms: number;
  created_at: string | null;
  finished_at: string | null;
}

export interface WorkflowEvent {
  seq: number;
  event_type: string;
  level: string;
  message: string;
  payload: Record<string, unknown>;
  created_at: string | null;
}

export interface WorkflowRun {
  id: string;
  tender_id: string;
  mode: string;
  status: string;
  phase: string;
  iteration: number;
  max_iterations: number;
  summary: string;
  pause_reason: string | null;
  paused_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  finished_at: string | null;
  budget: Record<string, number>;
  usage: { calls?: number; prompt_tokens?: number; completion_tokens?: number; ms?: number };
  finding_counts: WorkflowCounts;
  task_counts: WorkflowTaskCounts;
  interrupt: WorkflowInterrupt | null;
  state?: {
    working_memory?: string;
    decisions?: Array<Record<string, unknown>>;
    changed_seqs?: number[];
    write_seqs?: number[];
    clarify_conflicts?: Array<Record<string, unknown>>;
    allow_placeholders?: boolean;
  };
  tasks?: WorkflowTask[];
  events?: WorkflowEvent[];
}

export interface WorkflowOverview {
  tender_id: string;
  active: WorkflowRun | null;
  latest: WorkflowRun | null;
  history: WorkflowRun[];
  meta: WorkflowMeta | null;
  finding_counts: WorkflowCounts | null;
}

export interface FixAttempt {
  id: string;
  finding_id: string;
  task_id: string | null;
  section_id: number;
  before_version: number;
  after_version: number | null;
  before_revision_id: number | null;
  action: string;
  diff: {
    summary?: string;
    patches?: Array<{ old_text: string; new_text: string }>;
    before_excerpt?: string;
    after_excerpt?: string;
    rejection?: string;
    finding_ids?: string[];
  };
  used_evidence_refs: unknown[];
  status: string;
  reason: string | null;
  created_at: string | null;
}

export interface AgentFinding {
  id: string;
  run_id: string;
  tender_id: string;
  section_id: number;
  section_seq: number;
  section_title: string;
  fingerprint: string;
  severity: string;
  category: string;
  quote: string;
  issue: string;
  suggestion: string;
  evidence_refs: unknown[];
  source: string;
  auto_fixable: boolean;
  requires_user_input: boolean;
  status: string;
  attempt_count: number;
  max_attempts: number;
  first_seen_iteration: number;
  last_seen_iteration: number;
  resolved_by_task_id: string | null;
  created_at: string | null;
  updated_at: string | null;
  attempts_list: FixAttempt[];
}

export interface WorkflowFindingsOut {
  run_id: string;
  counts: WorkflowCounts;
  findings: AgentFinding[];
}

const BASE = "/api";

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = body.detail;
    const message =
      typeof detail === "string"
        ? detail
        : detail && typeof detail === "object" && "message" in detail
          ? String(detail.message)
          : `请求失败（${res.status}）`;
    if (
      res.status === 401 &&
      typeof window !== "undefined" &&
      !res.url.includes("/api/auth/")
    ) {
      window.dispatchEvent(new Event("zhibiao:unauthorized"));
    }
    throw new Error(message);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  list: () => fetch(`${BASE}/tenders`).then((r) => json<Tender[]>(r)),
  get: (id: string) => fetch(`${BASE}/tenders/${id}`).then((r) => json<Tender>(r)),
  documents: (id: string) =>
    fetch(`${BASE}/tenders/${id}/documents`).then((r) => json<TenderDocument[]>(r)),
  uploadDocument: (id: string, file: File, docType: string) => {
    const data = new FormData();
    data.append("file", file);
    data.append("doc_type", docType);
    return fetch(`${BASE}/tenders/${id}/documents`, { method: "POST", body: data }).then((r) =>
      json<TenderDocument>(r),
    );
  },
  removeDocument: (id: string, docId: string) =>
    fetch(`${BASE}/tenders/${id}/documents/${docId}`, { method: "DELETE" }).then((r) =>
      json<{ status: string }>(r),
    ),
  documentPage: (id: string, docId: string, pageNo: number) =>
    fetch(`${BASE}/tenders/${id}/documents/${docId}/pages/${pageNo}`).then((r) =>
      json<DocumentPageText>(r),
    ),
  clarifyConsistency: (id: string) =>
    fetch(`${BASE}/tenders/${id}/clarify-consistency`).then((r) => json<ConsistencyReport>(r)),
  ocrCapabilities: () => fetch(`${BASE}/ocr/capabilities`).then((r) => json<OcrCapabilities>(r)),
  ocrStatus: (id: string) =>
    fetch(`${BASE}/tenders/${id}/ocr`).then((r) => json<OcrStatus>(r)),
  startOcr: (id: string) =>
    fetch(`${BASE}/tenders/${id}/ocr`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ allow_ai_egress: true }),
    }).then((r) => json<Job>(r)),
  ocrDocument: (id: string, docId: string) =>
    fetch(`${BASE}/tenders/${id}/documents/${docId}/ocr`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ allow_ai_egress: true }),
    }).then((r) => json<TenderDocument>(r)),
  facts: (id: string) => fetch(`${BASE}/tenders/${id}/facts`).then((r) => json<Fact[]>(r)),
  selfcheck: (id: string) =>
    fetch(`${BASE}/tenders/${id}/selfcheck`).then((r) => json<SelfCheckReport>(r)),
  scores: (id: string) => fetch(`${BASE}/tenders/${id}/scores`).then((r) => json<Score[]>(r)),
  rejects: (id: string) => fetch(`${BASE}/tenders/${id}/rejects`).then((r) => json<Reject[]>(r)),
  sections: (id: string) => fetch(`${BASE}/tenders/${id}/sections`).then((r) => json<Section[]>(r)),
  issues: (id: string) => fetch(`${BASE}/tenders/${id}/issues`).then((r) => json<IssueReport>(r)),
  runs: (id: string) => fetch(`${BASE}/tenders/${id}/runs`).then((r) => json<Runs>(r)),
  regenerate: (id: string, sectionId: number) =>
    fetch(`${BASE}/tenders/${id}/sections/${sectionId}/regenerate`, { method: "POST" }).then((r) =>
      json<Job>(r),
    ),
  updateSection: (id: string, sectionId: number, blocks: Block[], version: number, title?: string) =>
    fetch(`${BASE}/tenders/${id}/sections/${sectionId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ blocks, version, title }),
    }).then((r) => json<Section>(r)),
  revisions: (id: string, sectionId: number) =>
    fetch(`${BASE}/tenders/${id}/sections/${sectionId}/revisions`).then((r) =>
      json<Revision[]>(r),
    ),
  restoreRevision: (id: string, sectionId: number, revisionId: number) =>
    fetch(`${BASE}/tenders/${id}/sections/${sectionId}/revisions/${revisionId}/restore`, {
      method: "POST",
    }).then((r) => json<Section>(r)),
  placeholders: (id: string) =>
    fetch(`${BASE}/tenders/${id}/placeholders`).then((r) =>
      json<{ total: number; items: Placeholder[] }>(r),
    ),
  fillPlaceholder: (
    id: string,
    payload: {
      section_id: number;
      version: number;
      block_index: number;
      pattern: string;
      value: string;
      row?: number | null;
      col?: number | null;
      occurrence?: number;
      offset?: number | null;
    },
  ) =>
    fetch(`${BASE}/tenders/${id}/placeholders/fill`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => json<Section>(r)),
  quote: (id: string) => fetch(`${BASE}/tenders/${id}/quote`).then((r) => json<Quote>(r)),
  saveQuote: (id: string, total: string, items: string[]) =>
    fetch(`${BASE}/tenders/${id}/quote`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ total, items }),
    }).then((r) => json<Quote>(r)),
  rerun: (id: string) =>
    fetch(`${BASE}/tenders/${id}/rerun`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: "full" }),
    }).then((r) => json<Job>(r)),
  rerunExtract: (id: string, module: string) =>
    fetch(`${BASE}/tenders/${id}/extract/${module}`, { method: "POST" }).then((r) =>
      json<Job>(r),
    ),
  upload: (file: File, mode: "auto" | "assist" = "assist") => {
    const data = new FormData();
    data.append("file", file);
    data.append("mode", mode);
    return fetch(`${BASE}/tenders`, { method: "POST", body: data }).then((r) =>
      json<{ tender: Tender; job: Job }>(r),
    );
  },
  workflowOverview: (tenderId: string) =>
    fetch(`${BASE}/workflow?tender_id=${encodeURIComponent(tenderId)}`).then((r) =>
      json<WorkflowOverview>(r),
    ),
  startWorkflow: (
    tenderId: string,
    mode: "full" | "improve",
    confirmOverwrite = false,
    maxIterations?: number,
  ) =>
    fetch(`${BASE}/workflow/runs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        tender_id: tenderId,
        mode,
        confirm_overwrite: confirmOverwrite,
        ...(maxIterations ? { max_iterations: maxIterations } : {}),
      }),
    }).then((r) => json<{ run: WorkflowRun; job: Job }>(r)),
  workflowRun: (runId: string) =>
    fetch(`${BASE}/workflow/runs/${runId}`).then((r) => json<{ run: WorkflowRun }>(r)),
  workflowEvents: (runId: string, afterSeq = 0) =>
    fetch(`${BASE}/workflow/runs/${runId}/events?after_seq=${afterSeq}`).then((r) =>
      json<{ run_id: string; status: string; phase: string; events: WorkflowEvent[] }>(r),
    ),
  workflowFindings: (runId: string) =>
    fetch(`${BASE}/workflow/runs/${runId}/findings`).then((r) => json<WorkflowFindingsOut>(r)),
  workflowResume: (
    runId: string,
    action: "continue" | "cancel",
    interruptId?: string,
    response: Record<string, unknown> = {},
  ) =>
    fetch(`${BASE}/workflow/runs/${runId}/resume`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ interrupt_id: interruptId, action, response }),
    }).then((r) => json<{ run: WorkflowRun; job?: Job }>(r)),
  workflowCancel: (runId: string) =>
    fetch(`${BASE}/workflow/runs/${runId}/cancel`, { method: "POST" }).then((r) =>
      json<{ run: WorkflowRun }>(r),
    ),
  acceptFinding: (findingId: string, reason = "") =>
    fetch(`${BASE}/workflow/findings/${findingId}/accept`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason }),
    }).then((r) => json<{ finding: AgentFinding }>(r)),
  retryFinding: (findingId: string) =>
    fetch(`${BASE}/workflow/findings/${findingId}/retry`, { method: "POST" }).then((r) =>
      json<{ finding: AgentFinding; run: WorkflowRun; job?: Job }>(r),
    ),
  rollbackAttempt: (attemptId: string) =>
    fetch(`${BASE}/workflow/fix-attempts/${attemptId}/rollback`, { method: "POST" }).then((r) =>
      json<{ attempt: FixAttempt; finding: AgentFinding }>(r),
    ),
  searchWorkflowHistory: (runId: string, q: string) =>
    fetch(
      `${BASE}/workflow/runs/${runId}/history/search?q=${encodeURIComponent(q)}&limit=20`,
    ).then((r) =>
      json<{
        run_id: string;
        items: Array<{ ref: string; kind: string; summary: string; created_at: string | null; section_id: number | null }>;
      }>(r),
    ),
  autofill: (id: string, dryRun: boolean, highOnly = true) =>
    fetch(`${BASE}/tenders/${id}/autofill`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dry_run: dryRun, high_only: highOnly }),
    }).then((r) => json<FillResult>(r)),
  autofillSelected: (id: string, items: FillApplyItem[]) =>
    fetch(`${BASE}/tenders/${id}/autofill`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dry_run: false, items }),
    }).then((r) => json<FillResult>(r)),
  bidder: () => fetch(`${BASE}/bidder`).then((r) => json<BidderProfile>(r)),
  materials: () => fetch(`${BASE}/bidder/materials`).then((r) => json<Materials>(r)),
  saveMaterials: (m: Materials) =>
    fetch(`${BASE}/bidder/materials`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ performances: m.performances, personnel: m.personnel }),
    }).then((r) => json<Materials>(r)),
  techParams: (id: string) =>
    fetch(`${BASE}/tenders/${id}/tech-params`).then((r) => json<TechParams>(r)),
  saveTechParams: (id: string, items: TechParamItem[]) =>
    fetch(`${BASE}/tenders/${id}/tech-params`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    }).then((r) => json<TechParams>(r)),
  saveBidder: (profile: BidderProfile) =>
    fetch(`${BASE}/bidder`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(profile),
    }).then((r) => json<BidderProfile>(r)),
  uploadStamp: (kind: string, file: File, name = "", heightCm?: number) => {
    const data = new FormData();
    data.append("file", file);
    data.append("kind", kind);
    if (name) data.append("name", name);
    if (heightCm) data.append("height_cm", String(heightCm));
    return fetch(`${BASE}/bidder/stamps`, { method: "POST", body: data }).then((r) =>
      json<Stamp[]>(r),
    );
  },
  deleteStamp: (id: string) =>
    fetch(`${BASE}/bidder/stamps/${id}`, { method: "DELETE" }).then((r) => json<Stamp[]>(r)),
  stampImageUrl: (stamp: Stamp) =>
    `${BASE}/bidder/stamps/${stamp.id}/image?v=${encodeURIComponent(stamp.created_at || stamp.id)}`,
  exportUrl: (id: string, toc = false, verify = false) =>
    `${BASE}/tenders/${id}/export?toc=${toc ? "true" : "false"}&verify=${verify ? "true" : "false"}`,
  exportJob: (id: string, toc = false, verify = false) =>
    fetch(
      `${BASE}/tenders/${id}/export/jobs?toc=${toc ? "true" : "false"}&verify=${verify ? "true" : "false"}`,
      { method: "POST" },
    ).then((r) => json<Job>(r)),
  exportDownloadUrl: (id: string, file?: string) =>
    `${BASE}/tenders/${id}/export/download${file ? `?file=${encodeURIComponent(file)}` : ""}`,
  checkReportUrl: (id: string) => `${BASE}/tenders/${id}/check/report`,
  review: (id: string) => fetch(`${BASE}/tenders/${id}/review`).then((r) => json<ReviewReport>(r)),
  startReview: (id: string) =>
    fetch(`${BASE}/tenders/${id}/review`, { method: "POST" }).then((r) => json<Job>(r)),
  exportHistory: (id: string) =>
    fetch(`${BASE}/tenders/${id}/export/history`).then((r) => json<{ items: ExportRecord[] }>(r)),
  deleteExportHistory: (id: string, file: string) =>
    fetch(`${BASE}/tenders/${id}/export/history?file=${encodeURIComponent(file)}`, {
      method: "DELETE",
    }).then((r) => json<{ removed: boolean; count: number; last_export: ExportRecord | null }>(r)),
  pruneExportHistory: (id: string, keep = 1) =>
    fetch(`${BASE}/tenders/${id}/export/history/prune?keep=${keep}`, { method: "DELETE" }).then((r) =>
      json<{ removed: number; count: number; last_export: ExportRecord | null }>(r),
    ),
  uploadTemplate: (id: string, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return fetch(`${BASE}/tenders/${id}/export/template`, { method: "POST", body: data }).then((r) =>
      json<Tender>(r),
    );
  },
  deleteTemplate: (id: string) =>
    fetch(`${BASE}/tenders/${id}/export/template`, { method: "DELETE" }).then((r) => json<Tender>(r)),
  cancelJob: (jobId: string) =>
    fetch(`${BASE}/jobs/${jobId}/cancel`, { method: "POST" }).then((r) =>
      json<{ status: string; cancelled: boolean; cancelling: boolean }>(r),
    ),
  deleteTender: (id: string) =>
    fetch(`${BASE}/tenders/${id}`, { method: "DELETE" }).then((r) =>
      json<{ deleted: boolean; purged: boolean }>(r),
    ),
  bidDocs: () => fetch(`${BASE}/bidcheck`).then((r) => json<BidDoc[]>(r)),
  bidCheckCapabilities: () =>
    fetch(`${BASE}/bidcheck/capabilities`).then((r) => json<{ semantic: boolean; reason: string }>(r)),
  uploadBidDoc: (file: File, tenderId?: string, allowAiEgress?: boolean) => {
    const data = new FormData();
    data.append("file", file);
    if (tenderId) data.append("tender_id", tenderId);
    if (allowAiEgress) data.append("allow_ai_egress", "true");
    return fetch(`${BASE}/bidcheck`, { method: "POST", body: data }).then((r) => json<BidDoc>(r));
  },
  deleteBidDoc: (id: string) =>
    fetch(`${BASE}/bidcheck/${id}`, { method: "DELETE" }).then((r) => {
      if (!r.ok) throw new Error(`删除失败：${r.status}`);
    }),
  recycleBin: () => fetch(`${BASE}/tenders/recycle-bin`).then((r) => json<RecycleBin>(r)),
  restoreTender: (id: string) =>
    fetch(`${BASE}/tenders/${id}/restore`, { method: "POST" }).then((r) => json<Tender>(r)),
  purgeTender: (id: string) =>
    fetch(`${BASE}/tenders/${id}/purge`, { method: "POST" }).then((r) => json<{ purged: boolean }>(r)),
  usage: (days = 30) =>
    fetch(`${BASE}/usage/summary?days=${days}`).then((r) => json<UsageDashboard>(r)),
  clearUsage: (tenderId?: string) => {
    const sp = new URLSearchParams();
    if (tenderId) sp.set("tender_id", tenderId);
    const qs = sp.toString();
    return fetch(`${BASE}/usage${qs ? `?${qs}` : ""}`, { method: "DELETE" }).then((r) =>
      json<{ deleted: number }>(r),
    );
  },
  audit: (params: {
    action?: string;
    result?: string;
    limit?: number;
    offset?: number;
  } = {}) => {
    const sp = new URLSearchParams();
    if (params.action) sp.set("action", params.action);
    if (params.result) sp.set("result", params.result);
    if (params.limit !== undefined) sp.set("limit", String(params.limit));
    if (params.offset !== undefined) sp.set("offset", String(params.offset));
    return fetch(`${BASE}/audit?${sp.toString()}`).then((r) => json<AuditResult>(r));
  },
  clearAudit: (params: { action?: string; result?: string } = {}) => {
    const sp = new URLSearchParams();
    if (params.action) sp.set("action", params.action);
    if (params.result) sp.set("result", params.result);
    const qs = sp.toString();
    return fetch(`${BASE}/audit${qs ? `?${qs}` : ""}`, { method: "DELETE" }).then((r) =>
      json<{ deleted: number }>(r),
    );
  },
  knowledgeDocs: () => fetch(`${BASE}/knowledge`).then((r) => json<KnowledgeDoc[]>(r)),
  knowledgeTypes: () =>
    fetch(`${BASE}/knowledge/types`).then((r) => json<{ types: Array<{ value: string; label: string }> }>(r)),
  uploadKnowledge: (file: File, meta: { title?: string; doc_type?: string; tags?: string; expiry_date?: string }) => {
    const data = new FormData();
    data.append("file", file);
    data.append("title", meta.title ?? "");
    data.append("doc_type", meta.doc_type ?? "other");
    data.append("tags", meta.tags ?? "");
    data.append("expiry_date", meta.expiry_date ?? "");
    return fetch(`${BASE}/knowledge`, { method: "POST", body: data }).then((r) => json<KnowledgeDoc>(r));
  },
  knowledgeDetail: (id: string) =>
    fetch(`${BASE}/knowledge/${id}`).then((r) => json<KnowledgeDetail>(r)),
  updateKnowledge: (
    id: string,
    patch: { title?: string; doc_type?: string; tags?: string[]; expiry_date?: string; enabled?: boolean },
  ) =>
    fetch(`${BASE}/knowledge/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }).then((r) => json<KnowledgeDoc>(r)),
  deleteKnowledge: (id: string) =>
    fetch(`${BASE}/knowledge/${id}`, { method: "DELETE" }).then((r) => json<{ deleted: boolean }>(r)),
  embedKnowledge: (id: string) =>
    fetch(`${BASE}/knowledge/${id}/embed`, { method: "POST" }).then((r) => json<{ embedded: number }>(r)),
  ocrKnowledge: (id: string) =>
    fetch(`${BASE}/knowledge/${id}/ocr`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ allow_ai_egress: true }),
    }).then((r) => json<KnowledgeDoc>(r)),
  searchKnowledge: (payload: { query: string; top_k?: number; doc_type?: string; semantic?: boolean }) =>
    fetch(`${BASE}/knowledge/search`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => json<KnowledgeSearchResult>(r)),
  rewriteSection: (
    tenderId: string,
    sectionId: number,
    payload: {
      block_index: number;
      mode: "expand" | "polish" | "shorten" | "rewrite";
      target_words?: number | null;
      instruction?: string;
      use_materials?: boolean;
    },
  ) =>
    fetch(`${BASE}/tenders/${tenderId}/sections/${sectionId}/rewrite`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => json<Job>(r)),
  rewriteSuggestion: (tenderId: string, rewriteId: string) =>
    fetch(`${BASE}/tenders/${tenderId}/rewrites/${rewriteId}`).then((r) => json<RewriteSuggestion>(r)),
  applyRewrite: (tenderId: string, rewriteId: string) =>
    fetch(`${BASE}/tenders/${tenderId}/rewrites/${rewriteId}/apply`, { method: "POST" }).then((r) =>
      json<Section>(r),
    ),
  discardRewrite: (tenderId: string, rewriteId: string) =>
    fetch(`${BASE}/tenders/${tenderId}/rewrites/${rewriteId}/discard`, { method: "POST" }).then((r) =>
      json<{ discarded: boolean }>(r),
    ),
  anonymity: (tenderId: string) =>
    fetch(`${BASE}/tenders/${tenderId}/anonymity`).then((r) => json<AnonymityReport>(r)),
  scoreMatrix: (tenderId: string) =>
    fetch(`${BASE}/tenders/${tenderId}/score-matrix`).then((r) => json<ScoreMatrix>(r)),
  decisionSheet: (tenderId: string) =>
    fetch(`${BASE}/tenders/${tenderId}/decision-sheet`).then((r) => json<DecisionSheet>(r)),
  page: (tenderId: string, pageNo: number) =>
    fetch(`${BASE}/tenders/${tenderId}/pages/${pageNo}`).then((r) => json<PageContent>(r)),
  pdfUrl: (tenderId: string, pageNo?: number | null) =>
    `${BASE}/tenders/${tenderId}/pdf${pageNo ? `#page=${pageNo}` : ""}`,
  authStatus: () => fetch(`${BASE}/auth/status`).then((r) => json<AuthStatus>(r)),
  bootstrap: (payload: { username: string; password: string; display_name: string }) =>
    fetch(`${BASE}/auth/bootstrap`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => json<AuthStatus>(r)),
  login: (payload: { username: string; password: string }) =>
    fetch(`${BASE}/auth/login`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => json<AuthStatus>(r)),
  logout: () => fetch(`${BASE}/auth/logout`, { method: "POST" }).then((r) => json<{ ok: boolean }>(r)),
  changePassword: (payload: { current_password: string; new_password: string }) =>
    fetch(`${BASE}/auth/password`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => json<AuthStatus>(r)),
  users: () => fetch(`${BASE}/users`).then((r) => json<User[]>(r)),
  createUser: (payload: { username: string; password: string; display_name: string; role: string }) =>
    fetch(`${BASE}/users`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => json<User>(r)),
  updateUser: (
    id: string,
    payload: { display_name?: string; role?: string; is_active?: boolean; password?: string },
  ) =>
    fetch(`${BASE}/users/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then((r) => json<User>(r)),
  deleteUser: (id: string) =>
    fetch(`${BASE}/users/${id}`, { method: "DELETE" }).then((r) => json<void>(r)),
};

export interface TenderDocument {
  id: string;
  filename: string;
  doc_type: string;
  doc_type_label: string;
  page_count: number;
  text_chars: number;
  status: string;
  size: number;
  error: string | null;
  created_at: string | null;
  scanned_pages: number[];
  ocr: OcrInfo | null;
}

export interface DocumentPageText {
  document_id: string;
  page_no: number;
  page_count: number;
  text: string;
}

export interface ConsistencySource {
  document_id: string | null;
  document_name: string;
  doc_type: string;
  doc_type_label: string;
  page: number | null;
  doc_value: string;
  state: "conflict" | "consistent" | "unverifiable";
  message: string;
  quote: string;
}

export interface ConsistencyItem {
  fact_key: string;
  label: string;
  state: "conflict" | "consistent" | "unverifiable";
  main_value: string;
  main_page: number | null;
  doc_value: string;
  document_id: string | null;
  document_name: string;
  doc_type: string;
  doc_type_label: string;
  page: number | null;
  quote: string;
  message: string;
  sources: ConsistencySource[];
}

export interface ConsistencyReport {
  summary: Record<string, number>;
  items: ConsistencyItem[];
  documents: Array<{ id: string; filename: string; doc_type: string; pages: number }>;
}
