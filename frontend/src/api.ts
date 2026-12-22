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

export type TemplateMode = "open" | "dark" | "both";

export interface TemplateSummary {
  page: string;
  page_width_cm: number;
  page_height_cm: number;
  sections: number;
  margins: { top: number; bottom: number; left: number; right: number };
  fonts: Record<string, { name: string; pt: number | null }>;
  header_text: string;
  footer_text: string;
  has_header_footer_image: boolean;
  images: number;
  tables: number;
  paragraphs: number;
  identity_hints: string[];
}

export interface BidTemplate {
  id: string;
  name: string;
  category: string;
  bid_mode: TemplateMode;
  is_default: boolean;
  owner_id?: string;
  owner_name?: string;
  can_edit?: boolean;
  readonly?: boolean;
  notes?: string[];
  filename: string;
  size: number;
  created_at: string;
  updated_at: string;
  summary: TemplateSummary;
}

export interface TemplatePreviewPage {
  page: number;
  image: string;
}

export interface TemplatePreview {
  template_id: string;
  template_name: string;
  page_count: number;
  shown_pages: number;
  truncated: boolean;
  renderer: string;
  cached: boolean;
  pages: TemplatePreviewPage[];
}

export interface Tender {
  id: string;
  filename: string;
  page_count: number;
  status: string;
  created_at: string | null;
  owner_id?: string | null;
  owner_name?: string;
  bidder_profile_id?: number | null;
  bidder_profile_name?: string;
  counts: TenderCounts;
  can_export: boolean;
  job: Job | null;
  last_export?: ExportRecord | null;
  has_template?: boolean;
  template_selected?: string;
  template_id?: string;
  template_name?: string;
  template_source?: string;
  template_reason?: string;
  bid_mode?: string;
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

export interface FillImage {
  file: string;
  marker: string;
  url: string;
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
  purchaser?: string;
  contract_no?: string;
  signed_at?: string;
  acceptance_at?: string;
  subject?: string;
  is_similar?: string;
  contact?: string;
}

export interface PersonItem {
  name: string;
  role: string;
  cert_no: string;
  cert_expiry: string;
  cert_name?: string;
  major?: string;
  title?: string;
  education?: string;
  work_years?: string;
  social_security_months?: string;
  phone?: string;
}

export interface Materials {
  performances: PerformanceItem[];
  personnel: PersonItem[];
  rechecked?: number;
  stats?: Record<string, number>;
}

export interface BidderChecklistItem {
  key: string;
  label: string;
  group: string;
  level: "must" | "suggest";
  status: "missing" | "risk" | "ok";
  detail: string;
  source: string;
  action_tab: "profile" | "performances" | "personnel" | "stamps" | "quote";
}

export interface BidderChecklist {
  tender_id: string;
  subject: string;
  items: BidderChecklistItem[];
  blocking: BidderChecklistItem[];
  ready: boolean;
  counts: {
    total: number;
    ok: number;
    missing: number;
    risk: number;
    must_missing: number;
    suggest_missing: number;
    must_risk: number;
  };
  summary: string;
}

export interface TechParamItem {
  item: string;
  required: string;
  offered: string;
  deviation: string;
  source?: string;
  needs_actual_value?: boolean;
  product_ref?: string;
}

export interface TechProductOption {
  key: string;
  label: string;
  product: string;
  model: string;
}

export interface TechParams {
  items: TechParamItem[];
  stats?: Record<string, number>;
  warnings?: string[];
  section?: { seq?: number | null; title?: string; replaced?: boolean };
  product_options?: TechProductOption[];
  selected_products?: string[];
  auto?: {
    status?: string;
    rows?: number;
    at?: string;
    section_title?: string;
  };
}

export interface Stamp {
  id: string;
  name: string;
  kind: "company_seal" | "legal_rep_seal" | "authorized_sign" | "other" | string;
  file: string;
  height_cm: number;
  created_at: string;
}

export interface BidderProfileSummary {
  id: number;
  name: string;
  is_default?: boolean;
  company_name: string;
  owner_id?: string | null;
  owner_name: string;
  can_edit: boolean;
  bound_projects: number;
  updated_at?: string | null;
}

export interface BidderProfile {
  id?: number;
  name?: string;
  is_default?: boolean;
  owner_id?: string | null;
  owner_name?: string;
  can_edit?: boolean;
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
  disabled_welfare_unit: string;
  company_name_en: string;
  business_term: string;
  registration_authority: string;
  company_website: string;
  fax: string;
  bidder_role: string;
  legal_rep_id_no: string;
  legal_rep_phone: string;
  office_postal_code: string;
  qualification_authority: string;
  qualification_issue_date: string;
  iso_cert_no: string;
  iso_cert_expiry: string;
  credit_rating: string;
  tax_credit_level: string;
  social_insurance_count: string;
  no_major_violation: string;
  bank_address: string;
  basic_account_license_no: string;
  authorized_rep_title: string;
  authorized_rep_phone: string;
  authorization_valid_until: string;
  contact_department: string;
  contact_title: string;
  audit_report_note: string;
  debt_ratio: string;
  bank_credit_line: string;
  credit_proof_note: string;
  product_brand: string;
  product_model: string;
  product_origin: string;
  executive_standard: string;
  production_license_no: string;
  inspection_report_no: string;
  warranty_period: string;
  supply_cycle: string;
  capacity_note: string;
  local_service_address: string;
  local_service_phone: string;
  after_sales_count: string;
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
  finding_id?: string;
  status?: string;
}

export interface AssistFixProposal {
  id: string;
  tender_id: string;
  section_id: number;
  section_seq: number;
  section_title: string;
  section_version: number;
  source_type: "rule" | "review" | string;
  source_key: string;
  rule_id: string;
  severity: string;
  category: string;
  issue_title: string;
  issue_detail: string;
  issue_suggestion: string;
  quote: string;
  action: string;
  summary: string;
  before_body: string;
  proposed_body: string;
  patches: Array<{ old_text: string; new_text: string }>;
  status: string;
  before_revision_id: number | null;
  applied_version: number | null;
  created_at: string | null;
  applied_at: string | null;
  rolled_back_at: string | null;
}

export interface AssistFixProposalIn {
  source_type: "rule" | "review";
  rule_id?: string;
  finding_id?: string;
  section_seq?: number | null;
  quote?: string;
  issue?: string;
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
  section_id?: number | null;
  section_seq?: number | null;
}

export interface AnonymityItem {
  key: string;
  label: string;
  risk: "high" | "medium" | "low" | "pass" | string;
  count: number;
  message: string;
  suggestion: string;
  locations: AnonymityLocation[];
  fingerprint?: string;
  kind?: string;
  ignored_at?: string;
  note?: string;
}

export interface DuplicateGroup {
  id?: string;
  fingerprint?: string;
  kind: "exact" | "similar" | string;
  category?: "template" | "format" | "content" | string;
  category_label?: string;
  similarity: number;
  count: number;
  preview: string;
  locations: AnonymityLocation[];
  ignored_at?: string;
  note?: string;
}

export interface AnonymityMode {
  selected: "auto" | "open" | "dark" | string;
  effective: "open" | "dark" | string;
  source: "auto" | "manual" | string;
  auto: "open" | "dark" | string;
  evidence: Array<{ page: number; keyword: string; snippet: string }>;
  labels?: Record<string, string>;
}

export interface AnonymityIgnored {
  items: AnonymityItem[];
  duplicates: DuplicateGroup[];
  total: number;
}

export interface AnonymityReport {
  items: AnonymityItem[];
  duplicates: DuplicateGroup[];
  mode?: AnonymityMode;
  ignored?: AnonymityIgnored;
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
  /** 还没有生成章节：后端返回空报告而不是报错，页面按未就绪空态提示 */
  not_ready?: boolean;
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
  rule_id?: string | null;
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

type QueryValue = string | number | boolean | undefined | null;

function qs(params: Record<string, QueryValue>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

function get<T>(path: string): Promise<T> {
  return fetch(`${BASE}${path}`).then((r) => json<T>(r));
}

function send<T>(method: string, path: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method };
  if (body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(body);
  }
  return fetch(`${BASE}${path}`, init).then((r) => json<T>(r));
}

const post = <T>(path: string, body?: unknown) => send<T>("POST", path, body);
const put = <T>(path: string, body: unknown) => send<T>("PUT", path, body);
const patch = <T>(path: string, body: unknown) => send<T>("PATCH", path, body);
const del = <T>(path: string) => send<T>("DELETE", path);
const upload = <T>(path: string, data: FormData) =>
  fetch(`${BASE}${path}`, { method: "POST", body: data }).then((r) => json<T>(r));

export const api = {
  list: () => get<Tender[]>("/tenders"),
  get: (id: string) => get<Tender>(`/tenders/${id}`),
  documents: (id: string) => get<TenderDocument[]>(`/tenders/${id}/documents`),
  uploadDocument: (id: string, file: File, docType: string) => {
    const data = new FormData();
    data.append("file", file);
    data.append("doc_type", docType);
    return upload<TenderDocument>(`/tenders/${id}/documents`, data);
  },
  removeDocument: (id: string, docId: string) =>
    del<{ status: string }>(`/tenders/${id}/documents/${docId}`),
  documentPage: (id: string, docId: string, pageNo: number) =>
    get<DocumentPageText>(`/tenders/${id}/documents/${docId}/pages/${pageNo}`),
  clarifyConsistency: (id: string) =>
    get<ConsistencyReport>(`/tenders/${id}/clarify-consistency`),
  ocrCapabilities: () => get<OcrCapabilities>("/ocr/capabilities"),
  ocrStatus: (id: string) => get<OcrStatus>(`/tenders/${id}/ocr`),
  startOcr: (id: string) => post<Job>(`/tenders/${id}/ocr`, { allow_ai_egress: true }),
  ocrDocument: (id: string, docId: string) =>
    post<TenderDocument>(`/tenders/${id}/documents/${docId}/ocr`, { allow_ai_egress: true }),
  facts: (id: string) => get<Fact[]>(`/tenders/${id}/facts`),
  saveFact: (
    id: string,
    factKey: string,
    payload: { value: string; unit?: string | null; page?: number | null; source_quote?: string | null },
  ) => put<Fact>(`/tenders/${id}/facts/${factKey}`, payload),
  selfcheck: (id: string) => get<SelfCheckReport>(`/tenders/${id}/selfcheck`),
  scores: (id: string) => get<Score[]>(`/tenders/${id}/scores`),
  rejects: (id: string) => get<Reject[]>(`/tenders/${id}/rejects`),
  sections: (id: string) => get<Section[]>(`/tenders/${id}/sections`),
  issues: (id: string) => get<IssueReport>(`/tenders/${id}/issues`),
  runs: (id: string) => get<Runs>(`/tenders/${id}/runs`),
  regenerate: (id: string, sectionId: number) =>
    post<Job>(`/tenders/${id}/sections/${sectionId}/regenerate`),
  updateSection: (id: string, sectionId: number, blocks: Block[], version: number, title?: string) =>
    patch<Section>(`/tenders/${id}/sections/${sectionId}`, { blocks, version, title }),
  revisions: (id: string, sectionId: number) =>
    get<Revision[]>(`/tenders/${id}/sections/${sectionId}/revisions`),
  restoreRevision: (id: string, sectionId: number, revisionId: number) =>
    post<Section>(`/tenders/${id}/sections/${sectionId}/revisions/${revisionId}/restore`),
  placeholders: (id: string) =>
    get<{ total: number; items: Placeholder[] }>(`/tenders/${id}/placeholders`),
  uploadFillImage: (id: string, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return upload<FillImage>(`/tenders/${id}/fill-images`, data);
  },
  fillImageUrl: (id: string, file: string) =>
    `${BASE}/tenders/${id}/fill-images/${encodeURIComponent(file)}`,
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
  ) => post<Section>(`/tenders/${id}/placeholders/fill`, payload),
  quote: (id: string) => get<Quote>(`/tenders/${id}/quote`),
  bidderChecklist: (id: string) => get<BidderChecklist>(`/tenders/${id}/bidder-checklist`),
  saveQuote: (id: string, total: string, items: string[]) =>
    put<Quote>(`/tenders/${id}/quote`, { total, items }),
  rerun: (id: string) => post<Job>(`/tenders/${id}/rerun`, { kind: "full" }),
  rerunExtract: (id: string, module: string) => post<Job>(`/tenders/${id}/extract/${module}`),
  upload: (file: File, mode: "auto" | "assist" = "assist", bidderProfileId?: number) => {
    const data = new FormData();
    data.append("file", file);
    data.append("mode", mode);
    if (bidderProfileId !== undefined && bidderProfileId !== null) {
      data.append("bidder_profile_id", String(bidderProfileId));
    }
    return upload<{ tender: Tender; job: Job }>("/tenders", data);
  },
  workflowOverview: (tenderId: string) =>
    get<WorkflowOverview>(`/workflow${qs({ tender_id: tenderId })}`),
  startWorkflow: (
    tenderId: string,
    mode: "full" | "improve",
    confirmOverwrite = false,
    maxIterations?: number,
  ) =>
    post<{ run: WorkflowRun; job: Job }>("/workflow/runs", {
      tender_id: tenderId,
      mode,
      confirm_overwrite: confirmOverwrite,
      ...(maxIterations ? { max_iterations: maxIterations } : {}),
    }),
  workflowRun: (runId: string) => get<{ run: WorkflowRun }>(`/workflow/runs/${runId}`),
  workflowEvents: (runId: string, afterSeq = 0) =>
    get<{ run_id: string; status: string; phase: string; events: WorkflowEvent[] }>(
      `/workflow/runs/${runId}/events${qs({ after_seq: afterSeq })}`,
    ),
  workflowFindings: (runId: string) =>
    get<WorkflowFindingsOut>(`/workflow/runs/${runId}/findings`),
  workflowResume: (
    runId: string,
    action: "continue" | "cancel",
    interruptId?: string,
    response: Record<string, unknown> = {},
  ) =>
    post<{ run: WorkflowRun; job?: Job }>(`/workflow/runs/${runId}/resume`, {
      interrupt_id: interruptId,
      action,
      response,
    }),
  workflowCancel: (runId: string) =>
    post<{ run: WorkflowRun }>(`/workflow/runs/${runId}/cancel`),
  acceptFinding: (findingId: string, reason = "") =>
    post<{ finding: AgentFinding }>(`/workflow/findings/${findingId}/accept`, { reason }),
  retryFinding: (findingId: string) =>
    post<{ finding: AgentFinding; run: WorkflowRun; job?: Job }>(
      `/workflow/findings/${findingId}/retry`,
    ),
  rollbackAttempt: (attemptId: string) =>
    post<{ attempt: FixAttempt; finding: AgentFinding }>(
      `/workflow/fix-attempts/${attemptId}/rollback`,
    ),
  searchWorkflowHistory: (runId: string, q: string) =>
    get<{
      run_id: string;
      items: Array<{
        ref: string;
        kind: string;
        summary: string;
        created_at: string | null;
        section_id: number | null;
      }>;
    }>(`/workflow/runs/${runId}/history/search${qs({ q, limit: 20 })}`),
  autofill: (id: string, dryRun: boolean, highOnly = true) =>
    post<FillResult>(`/tenders/${id}/autofill`, { dry_run: dryRun, high_only: highOnly }),
  autofillSelected: (id: string, items: FillApplyItem[]) =>
    post<FillResult>(`/tenders/${id}/autofill`, { dry_run: false, items }),
  bidderProfiles: () => get<BidderProfileSummary[]>("/bidder/profiles"),
  createBidderProfile: (input: { name?: string; company_name?: string; copy_from?: number }) =>
    post<BidderProfile>("/bidder/profiles", input),
  copyBidderProfile: (id: number, name?: string) =>
    post<BidderProfile>(`/bidder/profiles/${id}/copy`, name ? { name } : {}),
  renameBidderProfile: (id: number, name: string) =>
    patch<BidderProfile>(`/bidder/profiles/${id}`, { name }),
  deleteBidderProfile: (id: number) => del<{ ok: boolean }>(`/bidder/profiles/${id}`),
  bidder: (profileId?: number) => get<BidderProfile>(`/bidder${qs({ profile_id: profileId })}`),
  materials: (profileId?: number) =>
    get<Materials>(`/bidder/materials${qs({ profile_id: profileId })}`),
  saveMaterials: (m: Materials, profileId?: number) =>
    put<Materials>(`/bidder/materials${qs({ profile_id: profileId })}`, {
      performances: m.performances,
      personnel: m.personnel,
    }),
  techParams: (id: string) => get<TechParams>(`/tenders/${id}/tech-params`),
  saveTechParams: (id: string, items: TechParamItem[]) =>
    put<TechParams>(`/tenders/${id}/tech-params`, { items }),
  saveTechProducts: (id: string, selectedProducts: string[]) =>
    put<TechParams>(`/tenders/${id}/tech-params/products`, { selected_products: selectedProducts }),
  autoTechParams: (id: string) => post<TechParams>(`/tenders/${id}/tech-params/auto`, {}),
  saveBidder: (profile: BidderProfile, profileId?: number) =>
    put<BidderProfile>(`/bidder${qs({ profile_id: profileId })}`, profile),
  uploadStamp: (kind: string, file: File, name = "", heightCm?: number, profileId?: number) => {
    const data = new FormData();
    data.append("file", file);
    data.append("kind", kind);
    if (name) data.append("name", name);
    if (heightCm) data.append("height_cm", String(heightCm));
    return upload<Stamp[]>(`/bidder/stamps${qs({ profile_id: profileId })}`, data);
  },
  deleteStamp: (id: string, profileId?: number) =>
    del<Stamp[]>(`/bidder/stamps/${id}${qs({ profile_id: profileId })}`),
  stampImageUrl: (stamp: Stamp, profileId?: number) =>
    `${BASE}/bidder/stamps/${stamp.id}/image${qs({ profile_id: profileId, v: stamp.created_at || stamp.id })}`,
  exportUrl: (id: string, toc = false, verify = false, checklist = true) =>
    `${BASE}/tenders/${id}/export${qs({ toc, verify, checklist })}`,
  exportJob: (id: string, toc = false, verify = false, checklist = true) =>
    post<Job>(`/tenders/${id}/export/jobs${qs({ toc, verify, checklist })}`),
  exportDownloadUrl: (id: string, file?: string) =>
    `${BASE}/tenders/${id}/export/download${file ? `?file=${encodeURIComponent(file)}` : ""}`,
  checkReportUrl: (id: string) => `${BASE}/tenders/${id}/check/report`,
  review: (id: string) => get<ReviewReport>(`/tenders/${id}/review`),
  startReview: (id: string) => post<Job>(`/tenders/${id}/review`),
  createAssistFix: (id: string, payload: AssistFixProposalIn) =>
    post<AssistFixProposal>(`/tenders/${id}/assist-fix/proposals`, payload),
  listAssistFixes: (id: string, limit = 10) =>
    get<{ items: AssistFixProposal[] }>(`/tenders/${id}/assist-fix/proposals${qs({ limit })}`),
  applyAssistFix: (id: string, proposalId: string) =>
    post<AssistFixProposal>(`/tenders/${id}/assist-fix/proposals/${proposalId}/apply`),
  discardAssistFix: (id: string, proposalId: string) =>
    post<AssistFixProposal>(`/tenders/${id}/assist-fix/proposals/${proposalId}/discard`),
  rollbackAssistFix: (id: string, proposalId: string) =>
    post<AssistFixProposal>(`/tenders/${id}/assist-fix/proposals/${proposalId}/rollback`),
  exportHistory: (id: string) =>
    get<{ items: ExportRecord[] }>(`/tenders/${id}/export/history`),
  deleteExportHistory: (id: string, file: string) =>
    del<{ removed: boolean; count: number; last_export: ExportRecord | null }>(
      `/tenders/${id}/export/history${qs({ file })}`,
    ),
  pruneExportHistory: (id: string, keep = 1) =>
    del<{ removed: number; count: number; last_export: ExportRecord | null }>(
      `/tenders/${id}/export/history/prune${qs({ keep })}`,
    ),
  uploadTemplate: (id: string, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return upload<Tender>(`/tenders/${id}/export/template`, data);
  },
  deleteTemplate: (id: string) => del<Tender>(`/tenders/${id}/export/template`),
  templates: () =>
    get<{
      items: BidTemplate[];
      total: number;
      builtin: BidTemplate;
      modes: { value: TemplateMode; label: string }[];
    }>("/templates"),
  createTemplate: (
    file: File,
    input: { name?: string; category?: string; bid_mode?: TemplateMode; is_default?: boolean },
  ) => {
    const data = new FormData();
    data.append("file", file);
    data.append("name", input.name || "");
    data.append("category", input.category || "");
    data.append("bid_mode", input.bid_mode || "both");
    data.append("is_default", input.is_default ? "true" : "false");
    return upload<BidTemplate>("/templates", data);
  },
  updateTemplate: (
    id: string,
    body: Partial<Pick<BidTemplate, "name" | "category" | "bid_mode" | "is_default">>,
  ) => patch<BidTemplate>(`/templates/${id}`, body),
  replaceTemplateFile: (id: string, file: File) => {
    const data = new FormData();
    data.append("file", file);
    return upload<BidTemplate>(`/templates/${id}/file`, data);
  },
  deleteLibraryTemplate: (id: string) => del<{ deleted: boolean; id: string }>(`/templates/${id}`),
  copyLibraryTemplate: (id: string, name?: string) =>
    post<BidTemplate>(`/templates/${id}/copy`, name ? { name } : {}),
  previewTemplate: (id: string) => get<TemplatePreview>(`/templates/${id}/preview`),
  selectTemplate: (tenderId: string, templateId: string) =>
    put<Tender>(`/tenders/${tenderId}/template`, { template_id: templateId }),
  cancelJob: (jobId: string) =>
    post<{ status: string; cancelled: boolean; cancelling: boolean }>(`/jobs/${jobId}/cancel`),
  deleteTender: (id: string) =>
    del<{ deleted: boolean; purged: boolean }>(`/tenders/${id}`),
  bidDocs: () => get<BidDoc[]>("/bidcheck"),
  bidCheckCapabilities: () =>
    get<{ semantic: boolean; reason: string }>("/bidcheck/capabilities"),
  uploadBidDoc: (file: File, tenderId?: string, allowAiEgress?: boolean) => {
    const data = new FormData();
    data.append("file", file);
    if (tenderId) data.append("tender_id", tenderId);
    if (allowAiEgress) data.append("allow_ai_egress", "true");
    return upload<BidDoc>("/bidcheck", data);
  },
  deleteBidDoc: (id: string) =>
    fetch(`${BASE}/bidcheck/${id}`, { method: "DELETE" }).then((r) => {
      if (!r.ok) throw new Error(`删除失败：${r.status}`);
    }),
  recycleBin: () => get<RecycleBin>("/tenders/recycle-bin"),
  restoreTender: (id: string) => post<Tender>(`/tenders/${id}/restore`),
  purgeTender: (id: string) => post<{ purged: boolean }>(`/tenders/${id}/purge`),
  usage: (days = 30) => get<UsageDashboard>(`/usage/summary${qs({ days })}`),
  clearUsage: (tenderId?: string) => del<{ deleted: number }>(`/usage${qs({ tender_id: tenderId })}`),
  audit: (
    params: {
      action?: string;
      result?: string;
      limit?: number;
      offset?: number;
    } = {},
  ) => get<AuditResult>(`/audit${qs({ ...params })}`),
  clearAudit: (params: { action?: string; result?: string } = {}) =>
    del<{ deleted: number }>(`/audit${qs({ ...params })}`),
  knowledgeDocs: () => get<KnowledgeDoc[]>("/knowledge"),
  knowledgeTypes: () =>
    get<{ types: Array<{ value: string; label: string }> }>("/knowledge/types"),
  uploadKnowledge: (
    file: File,
    meta: { title?: string; doc_type?: string; tags?: string; expiry_date?: string },
  ) => {
    const data = new FormData();
    data.append("file", file);
    data.append("title", meta.title ?? "");
    data.append("doc_type", meta.doc_type ?? "other");
    data.append("tags", meta.tags ?? "");
    data.append("expiry_date", meta.expiry_date ?? "");
    return upload<KnowledgeDoc>("/knowledge", data);
  },
  knowledgeDetail: (id: string) => get<KnowledgeDetail>(`/knowledge/${id}`),
  updateKnowledge: (
    id: string,
    patchBody: { title?: string; doc_type?: string; tags?: string[]; expiry_date?: string; enabled?: boolean },
  ) => patch<KnowledgeDoc>(`/knowledge/${id}`, patchBody),
  deleteKnowledge: (id: string) => del<{ deleted: boolean }>(`/knowledge/${id}`),
  embedKnowledge: (id: string) => post<{ embedded: number }>(`/knowledge/${id}/embed`),
  ocrKnowledge: (id: string) =>
    post<KnowledgeDoc>(`/knowledge/${id}/ocr`, { allow_ai_egress: true }),
  searchKnowledge: (payload: {
    query: string;
    top_k?: number;
    doc_type?: string;
    semantic?: boolean;
  }) => post<KnowledgeSearchResult>("/knowledge/search", payload),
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
  ) => post<Job>(`/tenders/${tenderId}/sections/${sectionId}/rewrite`, payload),
  rewriteSuggestion: (tenderId: string, rewriteId: string) =>
    get<RewriteSuggestion>(`/tenders/${tenderId}/rewrites/${rewriteId}`),
  applyRewrite: (tenderId: string, rewriteId: string) =>
    post<Section>(`/tenders/${tenderId}/rewrites/${rewriteId}/apply`),
  discardRewrite: (tenderId: string, rewriteId: string) =>
    post<{ discarded: boolean }>(`/tenders/${tenderId}/rewrites/${rewriteId}/discard`),
  anonymity: (tenderId: string) => get<AnonymityReport>(`/tenders/${tenderId}/anonymity`),
  setAnonymityMode: (tenderId: string, mode: "auto" | "open" | "dark") =>
    put<AnonymityReport>(`/tenders/${tenderId}/anonymity/mode`, { mode }),
  ignoreAnonymity: (
    tenderId: string,
    payload: { kind: "item" | "duplicate"; key: string; fingerprint: string; note?: string },
  ) => post<AnonymityReport>(`/tenders/${tenderId}/anonymity/ignore`, payload),
  ignoreAnonymityDuplicates: (
    tenderId: string,
    items: Array<{ key: string; fingerprint: string }>,
    note?: string,
  ) =>
    post<AnonymityReport>(`/tenders/${tenderId}/anonymity/ignore-duplicates`, { items, note }),
  removeAnonymityIgnore: (tenderId: string, kind: "item" | "duplicate", key: string) =>
    del<AnonymityReport>(
      `/tenders/${tenderId}/anonymity/ignore/${kind}/${encodeURIComponent(key)}`,
    ),
  scoreMatrix: (tenderId: string) => get<ScoreMatrix>(`/tenders/${tenderId}/score-matrix`),
  decisionSheet: (tenderId: string) => get<DecisionSheet>(`/tenders/${tenderId}/decision-sheet`),
  page: (tenderId: string, pageNo: number) => get<PageContent>(`/tenders/${tenderId}/pages/${pageNo}`),
  pdfUrl: (tenderId: string, pageNo?: number | null) =>
    `${BASE}/tenders/${tenderId}/pdf${pageNo ? `#page=${pageNo}` : ""}`,
  authStatus: () => get<AuthStatus>("/auth/status"),
  bootstrap: (payload: { username: string; password: string; display_name: string }) =>
    post<AuthStatus>("/auth/bootstrap", payload),
  login: (payload: { username: string; password: string }) =>
    post<AuthStatus>("/auth/login", payload),
  logout: () => post<{ ok: boolean }>("/auth/logout"),
  changePassword: (payload: { current_password: string; new_password: string }) =>
    post<AuthStatus>("/auth/password", payload),
  users: () => get<User[]>("/users"),
  createUser: (payload: { username: string; password: string; display_name: string; role: string }) =>
    post<User>("/users", payload),
  updateUser: (
    id: string,
    payload: { display_name?: string; role?: string; is_active?: boolean; password?: string },
  ) => patch<User>(`/users/${id}`, payload),
  deleteUser: (id: string) => del<void>(`/users/${id}`),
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
