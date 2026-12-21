import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  api,
  type AnonymityReport,
  type AssistFixProposal,
  type AssistFixProposalIn,
  type FillApplyItem,
  type FillResult,
  type FillSuggestion,
  type Issue,
  type IssueReport,
  type Placeholder,
  type ReviewReport,
  type Section,
  type TechParamItem,
  type TechProductOption,
} from "../api";
import AnonymityPanel from "../components/AnonymityPanel";
import DuplicatePanel from "../components/DuplicatePanel";
import FillPreviewModal from "../components/FillPreviewModal";
import PlaceholderWorkbench from "../components/PlaceholderWorkbench";
import SourcePageLink from "../components/SourcePageLink";
import TenderHeader from "../components/TenderHeader";
import { STATE_TEXT } from "../format";
import { useJob } from "../useJob";
import { useTender } from "../useTender";

type Filter = "all" | "must_fix" | "ai" | "unverifiable" | "pass";
type CheckTab = "issues" | "todo" | "quote" | "tech";

const CHECK_TABS: Array<{ key: CheckTab; label: string }> = [
  { key: "issues", label: "问题清单" },
  { key: "todo", label: "待填项" },
  { key: "quote", label: "报价核对" },
  { key: "tech", label: "技术参数" },
];

const SEV_TEXT: Record<string, string> = { high: "高", medium: "中", low: "低" };
const SEV_TONE: Record<string, string> = { high: "bad", medium: "warn", low: "info" };
const SEV_RANK: Record<string, number> = { high: 0, medium: 1, low: 2 };
const RULE_AI_FIXABLE = new Set(["R02", "R04", "R05", "R06", "R07", "R08", "R13", "R14", "R22", "R23"]);
const ASSIST_STATUS: Record<string, string> = {
  pending: "待确认",
  applied: "已应用",
  discarded: "已放弃",
  rolled_back: "已回滚",
};

function isCheckTab(value: string | null): value is CheckTab {
  return CHECK_TABS.some((t) => t.key === value);
}

type OverviewTone = "bad" | "warn" | "info" | "muted";

type OverviewEntry = {
  key: string;
  source: string;
  title: string;
  detail?: string;
  meta?: string;
  level?: string;
  tone: OverviewTone;
  rank: number;
  filter?: Filter;
  rowId?: string;
  href?: string;
  scrollTarget?: string;
  assist?: AssistFixProposalIn;
  todo?: boolean;
};

export default function Check() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { tender, reload } = useTender(id);
  const [query, setQuery] = useSearchParams();
  const tabParam = query.get("tab");
  const filterParam = query.get("filter");
  const [tab, setTab] = useState<CheckTab>(isCheckTab(tabParam) ? tabParam : "issues");
  const [filter, setFilter] = useState<Filter>(
    filterParam === "ai" || filterParam === "must_fix" || filterParam === "unverifiable" || filterParam === "pass"
      ? filterParam
      : "all",
  );
  useEffect(() => {
    if (tabParam === "export" && id) {
      navigate(`/tenders/${id}/export`, { replace: true });
      return;
    }
    if (isCheckTab(tabParam)) setTab(tabParam);
  }, [tabParam, id, navigate]);
  useEffect(() => {
    const allowed: Filter[] = ["all", "must_fix", "ai", "unverifiable", "pass"];
    if (filterParam && allowed.includes(filterParam as Filter)) setFilter(filterParam as Filter);
  }, [filterParam]);

  function selectTab(next: CheckTab) {
    setTab(next);
    const params = new URLSearchParams(query);
    if (next === "issues") params.delete("tab");
    else params.set("tab", next);
    setQuery(params, { replace: true });
  }

  const [report, setReport] = useState<IssueReport | null>(null);
  const [anon, setAnon] = useState<AnonymityReport | null>(null);
  const [anonLoading, setAnonLoading] = useState(false);
  const [todos, setTodos] = useState<Placeholder[]>([]);
  const [todoTotal, setTodoTotal] = useState(0);
  const [review, setReview] = useState<ReviewReport | null>(null);
  const [reviewLoading, setReviewLoading] = useState(true);
  const [reviewStarting, setReviewStarting] = useState(false);
  const [reviewJobId, setReviewJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [filling, setFilling] = useState(false);
  const [applyingFill, setApplyingFill] = useState(false);
  const [fillPreview, setFillPreview] = useState<FillSuggestion[]>([]);
  const [previewReady, setPreviewReady] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [quoteTotal, setQuoteTotal] = useState("");
  const [quoteItems, setQuoteItems] = useState("");
  const [savingQuote, setSavingQuote] = useState(false);
  const [tech, setTech] = useState<TechParamItem[]>([]);
  const [techProducts, setTechProducts] = useState<TechProductOption[]>([]);
  const [selectedTechProducts, setSelectedTechProducts] = useState<string[]>([]);
  const [savingTech, setSavingTech] = useState(false);
  const [savingTechProducts, setSavingTechProducts] = useState(false);
  const [onlyPendingTech, setOnlyPendingTech] = useState(false);
  const [autoTechBusy, setAutoTechBusy] = useState(false);
  const [sections, setSections] = useState<Section[]>([]);
  const [assistProposal, setAssistProposal] = useState<AssistFixProposal | null>(null);
  const [assistBusy, setAssistBusy] = useState<string | null>(null);
  const [assistError, setAssistError] = useState<string | null>(null);
  const [assistHistory, setAssistHistory] = useState<AssistFixProposal[]>([]);

  useEffect(() => {
    if (!id) return;
    api
      .quote(id)
      .then((q) => {
        setQuoteTotal(q.total);
        setQuoteItems((q.items || []).join("\n"));
      })
      .catch(() => undefined);
    api
      .techParams(id)
      .then((t) => {
        setTech(t.items || []);
        setTechProducts(t.product_options || []);
        setSelectedTechProducts(t.selected_products || []);
      })
      .catch(() => undefined);
    api
      .sections(id)
      .then((rows) => setSections(rows))
      .catch(() => undefined);
  }, [id]);

  // 位置清单里只存 section_id，章节号与标题在页面上换成“第 8 章《授权委托书》”
  const secLabel = (sectionId: number | null) => {
    if (!sectionId) return "未定位";
    const s = sections.find((x) => x.id === sectionId);
    return s ? `第 ${s.seq} 章《${s.title}》` : `章节 #${sectionId}`;
  };

  async function loadAnonymity() {
    if (!id) return;
    setAnonLoading(true);
    setAnon(null);
    try {
      setAnon(await api.anonymity(id));
    } catch (e) {
      setAnon({
        items: [],
        duplicates: [],
        stats: { high: 0, medium: 0, low: 0, pass: 0, duplicate_groups: 0, paragraphs: 0, truncated: false },
        meta: {},
        error: (e as Error).message,
      });
    } finally {
      setAnonLoading(false);
    }
  }

  async function loadReview() {
    if (!id) return;
    try {
      setReview(await api.review(id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setReviewLoading(false);
    }
  }

  async function loadAssistHistory() {
    if (!id) return;
    try {
      const res = await api.listAssistFixes(id, 6);
      setAssistHistory(res.items || []);
    } catch {
      setAssistHistory([]);
    }
  }

  async function startAssistFix(payload: AssistFixProposalIn, key: string) {
    if (!id || assistBusy) return;
    setAssistBusy(key);
    setAssistError(null);
    setNote(null);
    try {
      const proposal = await api.createAssistFix(id, payload);
      setAssistProposal(proposal);
    } catch (e) {
      setAssistError((e as Error).message);
    } finally {
      setAssistBusy(null);
    }
  }

  async function refreshAfterAssist() {
    if (!id) return;
    const [nextReport, nextTodos, nextReview] = await Promise.all([
      api.issues(id),
      api.placeholders(id),
      api.review(id).catch(() => null),
    ]);
    setReport(nextReport);
    setTodos(nextTodos.items);
    setTodoTotal(nextTodos.total);
    if (nextReview) setReview(nextReview);
    reload();
    void loadAnonymity();
    void loadAssistHistory();
  }

  async function applyAssistProposal() {
    if (!id || !assistProposal || assistBusy) return;
    setAssistBusy("apply");
    setAssistError(null);
    try {
      const next = await api.applyAssistFix(id, assistProposal.id);
      setAssistProposal(next);
      setNote(`已应用第 ${next.section_seq} 章《${next.section_title}》的 AI 修复，规则检查已刷新。`);
      await refreshAfterAssist();
    } catch (e) {
      setAssistError((e as Error).message);
    } finally {
      setAssistBusy(null);
    }
  }

  async function rollbackAssist(proposal: AssistFixProposal) {
    if (!id || assistBusy) return;
    setAssistBusy(`rollback-${proposal.id}`);
    setAssistError(null);
    try {
      const next = await api.rollbackAssistFix(id, proposal.id);
      if (assistProposal?.id === proposal.id) setAssistProposal(next);
      setNote(`已回滚第 ${next.section_seq} 章《${next.section_title}》的 AI 修复，规则检查已刷新。`);
      await refreshAfterAssist();
    } catch (e) {
      setAssistError((e as Error).message);
    } finally {
      setAssistBusy(null);
    }
  }

  async function closeAssistModal() {
    if (assistBusy === "apply") return;
    if (id && assistProposal?.status === "pending") {
      try {
        await api.discardAssistFix(id, assistProposal.id);
      } catch {
        /* 建议已失效时直接关闭即可 */
      }
      void loadAssistHistory();
    }
    setAssistProposal(null);
    setAssistError(null);
  }

  async function refreshAfterFill(): Promise<number> {
    if (!id) return 0;
    const [nextReport, nextTodos, preview, nextReview] = await Promise.all([
      api.issues(id),
      api.placeholders(id),
      api
        .autofill(id, true, false)
        .catch((): FillResult => ({ items: [], applied: 0, sections: 0 })),
      api.review(id).catch(() => null),
    ]);
    setReport(nextReport);
    setTodos(nextTodos.items);
    setTodoTotal(nextTodos.total);
    setFillPreview(preview.items);
    setPreviewReady(true);
    if (nextReview) setReview(nextReview);
    reload();
    void loadAnonymity();
    return nextTodos.total;
  }

  useEffect(() => {
    if (!id) return;
    setPreviewReady(false);
    setFillPreview([]);
    setReviewLoading(true);
    api
      .issues(id)
      .then(setReport)
      .catch((e) => setError((e as Error).message));
    api
      .placeholders(id)
      .then((r) => {
        setTodos(r.items);
        setTodoTotal(r.total);
      })
      .catch(() => {
        setTodos([]);
        setTodoTotal(0);
      });
    api
      .review(id)
      .then(setReview)
      .catch(() => setReview(null))
      .finally(() => setReviewLoading(false));
    api
      .autofill(id, true, false)
      .then((p) => {
        setFillPreview(p.items);
        setPreviewReady(true);
      })
      .catch(() => {
        setFillPreview([]);
        setPreviewReady(true);
      });
    void loadAnonymity();
    void loadAssistHistory();
  }, [id]);

  const reviewJob = useJob(reviewJobId, (done) => {
    setReviewJobId(null);
    setReviewStarting(false);
    if (done.status === "done") {
      setNote("独立审查完成，结果已并入问题清单。");
      void loadReview();
    } else if (done.status === "failed") {
      setError(`审查失败：${done.error || "未知错误"}`);
    } else {
      setNote("已停止审查。");
    }
  });
  const reviewRunning = !!reviewJob && (reviewJob.status === "pending" || reviewJob.status === "running");

  async function startReview() {
    if (!id || reviewStarting || reviewJobId) return;
    setReviewStarting(true);
    setError(null);
    setNote(null);
    try {
      const next = await api.startReview(id);
      setReviewJobId(next.id);
    } catch (e) {
      setError((e as Error).message);
      setReviewStarting(false);
    }
  }

  const stats = report?.stats;
  const items = report?.items ?? [];
  const findings = [...(review?.findings ?? [])].sort(
    (a, b) => (SEV_RANK[a.severity] ?? 9) - (SEV_RANK[b.severity] ?? 9) || a.section_seq - b.section_seq,
  );
  const reviewCounts = {
    high: findings.filter((f) => f.severity === "high").length,
    medium: findings.filter((f) => f.severity === "medium").length,
    low: findings.filter((f) => f.severity === "low").length,
  };
  const filteredRules: Issue[] =
    filter === "ai" ? [] : items.filter((i: Issue) => filter === "all" || i.state === filter);
  const filteredFindings = filter === "all" || filter === "ai" ? findings : [];
  const resultCount = filteredRules.length + filteredFindings.length;
  const canExport = !!tender?.can_export || !!stats?.can_export;
  const passN = stats?.pass_ ?? 0;
  const mustN = stats?.must_fix ?? 0;
  const unvN = stats?.unverifiable ?? 0;
  const ruleTotal = stats?.total ?? passN + mustN + unvN;
  const issueBadge = mustN + findings.length;
  const techPendingCount = tech.filter((row) => row.needs_actual_value).length;
  const techMatchedCount = tech.filter((row) => row.source === "profile").length;

  const anonItems = (anon?.items ?? []).filter((item) => item.key !== "duplicates");
  const anonActive = anonItems.filter((item) => item.risk !== "pass");
  const anonHigh = anonActive.filter((item) => item.risk === "high").length;
  const anonAttention = anonActive.filter((item) => item.risk === "medium" || item.risk === "low").length;
  const duplicates = anon?.duplicates ?? [];
  const duplicateStats = { content: 0, format: 0, template: 0, exact: 0, similar: 0 };
  for (const group of duplicates) {
    const category = group.category || "content";
    if (category === "format") duplicateStats.format += 1;
    else if (category === "template") duplicateStats.template += 1;
    else duplicateStats.content += 1;
    if (group.kind === "exact") duplicateStats.exact += 1;
    else duplicateStats.similar += 1;
  }

  const overviewEntries: OverviewEntry[] = [];
  for (const issue of items) {
    if (issue.state === "pass") continue;
    const locations = issue.locations ?? [];
    const meta = locations.length
      ? locations.length === 1
        ? secLabel(locations[0].section_id)
        : `${secLabel(locations[0].section_id)} 等 ${locations.length} 处`
      : issue.page
        ? `第 ${issue.page} 页`
        : "";
    overviewEntries.push({
      key: `rule-${issue.id}`,
      source: issue.rule_id,
      title: issue.message,
      detail: issue.suggestion || issue.reason || "",
      meta,
      level: STATE_TEXT[issue.state] ?? issue.state,
      tone: issue.state === "must_fix" ? "bad" : "warn",
      rank: issue.state === "must_fix" ? 0 : 2,
      filter: "all",
      rowId: `issue-row-${issue.id}`,
      todo: issue.rule_id === "R24" && issue.state !== "pass" && todoTotal > 0,
      assist:
        issue.state === "must_fix" && RULE_AI_FIXABLE.has(issue.rule_id)
          ? { source_type: "rule", rule_id: issue.rule_id }
          : undefined,
    });
  }
  findings.forEach((finding, idx) => {
    const sec = sections.find((s) => s.seq === finding.section_seq);
    const meta: string[] = [];
    if (finding.category) meta.push(finding.category);
    if (finding.quote) meta.push(`原文：“${finding.quote}”`);
    overviewEntries.push({
      key: `ai-${finding.section_seq}-${idx}`,
      source: "AI 审查",
      title: `第 ${finding.section_seq} 章${sec ? `《${sec.title}》` : ""}：${finding.issue}`,
      detail: finding.suggestion ? `建议：${finding.suggestion}` : "",
      meta: meta.join(" · "),
      level: `${SEV_TEXT[finding.severity] ?? finding.severity}风险${review?.stale ? " · 已过期" : ""}`,
      tone: finding.severity === "high" ? "bad" : finding.severity === "medium" ? "warn" : "info",
      rank: finding.severity === "high" ? 0 : finding.severity === "medium" ? 1 : 2,
      filter: "all",
      rowId: `ai-row-${idx}`,
      href: id && sec ? `/tenders/${id}/outline?section=${sec.id}` : undefined,
      assist: review?.stale || !sec || sec.strategy !== "llm"
        ? undefined
        : {
            source_type: "review",
            finding_id: finding.finding_id,
            section_seq: finding.section_seq,
            quote: finding.quote,
            issue: finding.issue,
          },
    });
  });
  for (const item of anonActive) {
    const loc = item.locations?.[0];
    const snippet = loc?.snippet
      ? `${loc.where}：${loc.snippet.slice(0, 80)}${loc.snippet.length > 80 ? "…" : ""}`
      : loc?.where || "";
    overviewEntries.push({
      key: `anon-${item.key}`,
      source: "暗标自检",
      title: `${item.label}${item.count > 0 ? `（${item.count} 处）` : ""}`,
      detail: [item.message, item.suggestion ? `建议：${item.suggestion}` : ""].filter(Boolean).join("\n"),
      meta: snippet,
      level: item.risk === "high" ? "高风险" : item.risk === "medium" ? "中风险" : "提醒",
      tone: item.risk === "high" ? "bad" : item.risk === "medium" ? "warn" : "info",
      rank: item.risk === "high" ? 0 : item.risk === "medium" ? 1 : 2,
      href: id && loc?.section_id ? `/tenders/${id}/outline?section=${loc.section_id}` : undefined,
      scrollTarget: "anonymity-detail",
    });
  }
  duplicates.forEach((group, idx) => {
    const loc = group.locations?.[0];
    const category = group.category || "content";
    const categoryLabel =
      category === "format" ? "格式章" : category === "template" ? "模板说明" : "正文实质";
    const kindLabel = group.kind === "exact" ? "完全一致" : "高相似";
    const similar = group.kind === "similar" ? ` · 相似度 ${Math.round((group.similarity || 0) * 100)}%` : "";
    overviewEntries.push({
      key: `dup-${group.id || idx}`,
      source: "内部重复",
      title: `${categoryLabel} · ${kindLabel}（出现 ${group.count} 次${similar}）`,
      detail: group.preview || "",
      meta: loc ? `${loc.where}${group.locations.length > 1 ? ` 等 ${group.locations.length} 处` : ""}` : "",
      level: kindLabel,
      tone: category === "content" ? "warn" : category === "format" ? "info" : "muted",
      rank: category === "content" ? 1 : 2,
      href: id && loc?.section_id ? `/tenders/${id}/outline?section=${loc.section_id}` : undefined,
      scrollTarget: "duplicates-detail",
    });
  });
  overviewEntries.sort((a, b) => a.rank - b.rank);

  function scrollToId(target: string) {
    window.setTimeout(() => document.getElementById(target)?.scrollIntoView({ behavior: "smooth", block: "start" }), 40);
  }

  function openDetails(rowId: string, nextFilter: Filter) {
    setFilter(nextFilter);
    scrollToId(rowId);
  }

  async function saveQuote() {
    if (!id) return;
    setSavingQuote(true);
    setError(null);
    setNote(null);
    try {
      const items = quoteItems
        .split("\n")
        .map((x) => x.trim())
        .filter(Boolean);
      await api.saveQuote(id, quoteTotal.trim(), items);
      setNote("报价已保存，R15 限价与 R16 分项合计已重算。");
      const [nextReport, nextTodos] = await Promise.all([api.issues(id), api.placeholders(id)]);
      setReport(nextReport);
      setTodos(nextTodos.items);
      setTodoTotal(nextTodos.total);
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSavingQuote(false);
    }
  }

  function patchTech(index: number, key: keyof TechParamItem, value: string) {
    setTech((rows) =>
      rows.map((row, i) =>
        i === index
          ? { ...row, [key]: value, source: "manual", needs_actual_value: false }
          : row,
      ),
    );
  }

  function toggleTechProduct(key: string) {
    setSelectedTechProducts((prev) =>
      prev.includes(key) ? prev.filter((item) => item !== key) : [...prev, key],
    );
  }

  async function saveTech() {
    if (!id) return;
    setSavingTech(true);
    setError(null);
    setNote(null);
    try {
      const saved = await api.saveTechParams(
        id,
        tech.filter((x) => x.item.trim()),
      );
      setTech(saved.items || []);
      setTechProducts(saved.product_options || []);
      setSelectedTechProducts(saved.selected_products || []);
      setNote("技术参数对照已保存，R12 负偏离检查已重算。");
      const [nextReport, nextTodos] = await Promise.all([api.issues(id), api.placeholders(id)]);
      setReport(nextReport);
      setTodos(nextTodos.items);
      setTodoTotal(nextTodos.total);
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSavingTech(false);
    }
  }

  async function applyTechProducts() {
    if (!id || savingTechProducts) return;
    setSavingTechProducts(true);
    setError(null);
    setNote(null);
    try {
      const res = await api.saveTechProducts(id, selectedTechProducts);
      const items = res.items || [];
      setTech(items);
      setTechProducts(res.product_options || []);
      setSelectedTechProducts(res.selected_products || []);
      const matched = items.filter((x) => x.source === "profile").length;
      const pending = items.filter((x) => x.needs_actual_value).length;
      setNote(
        `已按所选产品匹配：${matched} 条已匹配产品参数${
          pending ? `，还有 ${pending} 条待补实际值` : ""
        }；手改过的行不会被覆盖。`,
      );
      const [nextReport, nextTodos] = await Promise.all([api.issues(id), api.placeholders(id)]);
      setReport(nextReport);
      setTodos(nextTodos.items);
      setTodoTotal(nextTodos.total);
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSavingTechProducts(false);
    }
  }

  async function autoTech() {
    if (!id || autoTechBusy) return;
    if (
      tech.length > 0 &&
      !window.confirm("将根据招标文件采购需求重新提取，并覆盖当前技术参数对照表，继续吗？")
    ) {
      return;
    }
    setAutoTechBusy(true);
    setError(null);
    setNote(null);
    try {
      const res = await api.autoTechParams(id);
      const items = res.items || [];
      setTech(items);
      setTechProducts(res.product_options || []);
      setSelectedTechProducts(res.selected_products || []);
      if (items.length) {
        const where =
          res.section?.replaced && res.section.title ? `，并写入《${res.section.title}》` : "";
        const pending = items.filter((x) => x.needs_actual_value).length;
        setNote(
          `已从采购需求提取 ${items.length} 条技术参数${where}${
            pending ? `，其中 ${pending} 条数值参数待补实际值` : ""
          }；导出前请逐条核对。`,
        );
      } else {
        setNote(res.warnings?.[0] || "未提取到逐条技术参数，请手工录入。");
      }
      const [nextReport, nextTodos] = await Promise.all([api.issues(id), api.placeholders(id)]);
      setReport(nextReport);
      setTodos(nextTodos.items);
      setTodoTotal(nextTodos.total);
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setAutoTechBusy(false);
    }
  }

  async function openFillPreview() {
    if (!id) return;
    setFilling(true);
    setError(null);
    setNote(null);
    try {
      const preview = await api.autofill(id, true, false);
      setFillPreview(preview.items);
      setPreviewReady(true);
      setPreviewOpen(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setFilling(false);
    }
  }

  async function applyFillSelection(items: Array<{ suggestion: FillSuggestion; value: string }>) {
    if (!id || items.length === 0) return;
    setApplyingFill(true);
    setError(null);
    setNote(null);
    try {
      const payload: FillApplyItem[] = items.map(({ suggestion: s, value }) => ({
        section_id: s.section_id,
        block_index: s.block_index,
        row: s.row,
        col: s.col,
        pattern: s.pattern,
        occurrence: s.occurrence,
        offset: s.offset,
        value,
      }));
      const result = await api.autofillSelected(id, payload);
      setPreviewOpen(false);
      const remaining = await refreshAfterFill();
      setNote(`已回填 ${result.applied} 处，覆盖 ${result.sections} 章；待填清单还剩 ${remaining} 个空位。`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setApplyingFill(false);
    }
  }

  async function autoFillHigh() {
    if (!id || applyingFill) return;
    setApplyingFill(true);
    setError(null);
    setNote(null);
    try {
      let items = fillPreview.filter((s) => s.confidence === "high");
      if (!previewReady) {
        const preview = await api.autofill(id, true, false);
        setFillPreview(preview.items);
        setPreviewReady(true);
        items = preview.items.filter((s) => s.confidence === "high");
      }
      if (items.length === 0) {
        setNote("暂无可自动回填的高置信项，请到待填清单人工补充。");
        return;
      }
      const payload: FillApplyItem[] = items.map((s) => ({
        section_id: s.section_id,
        block_index: s.block_index,
        row: s.row,
        col: s.col,
        pattern: s.pattern,
        occurrence: s.occurrence,
        offset: s.offset,
        value: s.value,
      }));
      const result = await api.autofillSelected(id, payload);
      const remaining = await refreshAfterFill();
      setNote(`已自动回填 ${result.applied} 处高置信项，覆盖 ${result.sections} 章；待填清单还剩 ${remaining} 个空位。`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setApplyingFill(false);
    }
  }

  const slotTotal = Math.max(todoTotal, todos.length);
  const previewHigh = fillPreview.filter((s) => s.confidence === "high").length;
  const previewMedium = fillPreview.filter((s) => s.confidence === "medium").length;
  const previewLow = fillPreview.filter((s) => s.confidence === "low").length;
  const previewManual = Math.max(slotTotal - fillPreview.length, 0);
  const barPct = (n: number) => `${slotTotal > 0 ? Math.min(100, (n / slotTotal) * 100) : 0}%`;
  const anonPassed = anonItems.filter((item) => item.risk === "pass");
  const anonReady = !!anon && !anon.not_ready && !anon.error;
  const reviewCardTone =
    reviewLoading || !review?.at
      ? "muted"
      : review.stale
        ? "warn"
        : reviewCounts.high
          ? "bad"
          : findings.length
            ? "warn"
            : "ok";
  const reviewSummary = reviewLoading
    ? "正在读取审查结果"
    : !review?.at
      ? "还没有运行独立审查"
      : review.stale
        ? `高 ${reviewCounts.high} · 中 ${reviewCounts.medium} · 低 ${reviewCounts.low}（正文已修改，已过期）`
        : findings.length
          ? `高 ${reviewCounts.high} · 中 ${reviewCounts.medium} · 低 ${reviewCounts.low}`
          : "未发现明显问题";
  const anonCardTone = !anonReady ? "muted" : anonHigh ? "bad" : anonAttention ? "warn" : "ok";
  const anonSummary =
    anonLoading || !anon
      ? "正在读取暗标自检结果"
      : !anonReady
        ? anon.not_ready
          ? "还没有生成章节"
          : anon.error
            ? "自检未跑通"
            : "暗标自检未就绪"
        : `高风险 ${anonHigh} · 提醒 ${anonAttention} · 通过 ${anonPassed.length} 项`;
  const dupCardTone = !anonReady ? "muted" : duplicates.length ? (duplicateStats.content ? "warn" : "info") : "ok";
  const dupSummary =
    anonLoading || !anon
      ? "正在读取内部重复扫描结果"
      : !anonReady
        ? "内部重复未扫描"
        : duplicates.length
          ? `位置分类：正文实质 ${duplicateStats.content} · 格式章 ${duplicateStats.format} · 模板说明 ${duplicateStats.template}；匹配程度：完全一致 ${duplicateStats.exact} · 高相似 ${duplicateStats.similar}`
          : "未发现重复或高相似段落";

  return (
    <div className="page">
      <TenderHeader tender={tender} active="check" />

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <nav className="subtab-bar" aria-label="检查分区">
        {CHECK_TABS.map((t) => {
          const badge =
            t.key === "issues"
              ? issueBadge > 0
                ? issueBadge
                : null
              : t.key === "todo"
                ? slotTotal
                : t.key === "tech"
                  ? tech.length
                  : null;
          return (
            <button
              key={t.key}
              type="button"
              className={`subtab${tab === t.key ? " active" : ""}`}
              onClick={() => selectTab(t.key)}
            >
              {t.label}
              {badge !== null && badge > 0 && <span>{badge}</span>}
            </button>
          );
        })}
      </nav>

      {tab === "issues" && (
        <>
      <section className="panel problem-overview">
        <header className="panel-head overview-head">
          <div>
            <h2>问题总览</h2>
            <p className="muted small">
              统一汇总规则检查、AI 独立审查、暗标与内部重复；内容类问题可直接点「AI 修复」生成补丁预览，确认后应用并自动重检。
            </p>
          </div>
          <div className="overview-gate">
            {review?.stale && !reviewLoading && <span className="badge warn">AI 审查已过期</span>}
            <span className={`badge ${canExport ? "ok" : "bad"}`}>
              {canExport ? "交付闸门：允许导出" : "交付闸门：禁止导出"}
            </span>
            {canExport && mustN > 0 && (
              <span className="muted small">还有 {mustN} 条必须修，建议导出前处理</span>
            )}
            {!canExport && <span className="muted small">存在 blocker，先修再导</span>}
          </div>
        </header>

        {assistError && (
          <div className="alert bad assist-error">
            <span>{assistError}</span>
            <button type="button" className="link-button" onClick={() => setAssistError(null)}>
              关闭
            </button>
          </div>
        )}

        <div className="overview-cards">
          <button type="button" className="overview-card ok" onClick={() => openDetails("issues-detail", "pass")}>
            <small>规则通过</small>
            <strong>{stats?.pass_ ?? "—"}</strong>
            <em>共 {ruleTotal} 条规则</em>
          </button>
          <button type="button" className="overview-card bad" onClick={() => openDetails("issues-detail", "must_fix")}>
            <small>规则必须修</small>
            <strong>{stats?.must_fix ?? "—"}</strong>
            <em>建议导出前处理</em>
          </button>
          <button
            type="button"
            className="overview-card warn"
            onClick={() => openDetails("issues-detail", "unverifiable")}
          >
            <small>无法核验</small>
            <strong>{stats?.unverifiable ?? "—"}</strong>
            <em>缺少足够信息</em>
          </button>
          <button type="button" className={`overview-card ${reviewCardTone}`} onClick={() => openDetails("issues-detail", "ai")}>
            <small>AI 独立审查</small>
            <strong>{reviewLoading ? "…" : review?.at ? findings.length : "—"}</strong>
            <em>{reviewSummary}</em>
          </button>
          <button type="button" className={`overview-card ${anonCardTone}`} onClick={() => scrollToId("anonymity-detail")}>
            <small>暗标风险</small>
            <strong>{anonReady ? anonActive.length : "—"}</strong>
            <em>{anonSummary}</em>
          </button>
          <button type="button" className={`overview-card ${dupCardTone}`} onClick={() => scrollToId("duplicates-detail")}>
            <small>内部重复段落</small>
            <strong>{anonReady ? duplicates.length : "—"}</strong>
            <em>{dupSummary}</em>
          </button>
        </div>

        <div className="overview-list-head">
          <h3>问题明细（{overviewEntries.length} 条，全部展开）</h3>
          {anon?.ignored?.total ? <span className="muted small">另有 {anon.ignored.total} 项已忽略</span> : null}
        </div>
        {overviewEntries.length === 0 ? (
          <p className="empty">当前没有需要处理的问题；已通过项可在下方明细查看。</p>
        ) : (
          <ul className="overview-list">
            {overviewEntries.map((entry) => (
              <li key={entry.key} className={`overview-item ${entry.tone}`}>
                <div className="ov-item-top">
                  <span className="ov-source">{entry.source}</span>
                  {entry.level && (
                    <span
                      className={`badge ${
                        entry.tone === "bad"
                          ? "bad"
                          : entry.tone === "warn"
                            ? "warn"
                            : entry.tone === "info"
                              ? "info"
                              : "muted"
                      }`}
                    >
                      {entry.level}
                    </span>
                  )}
                  <strong className="ov-item-title">{entry.title}</strong>
                </div>
                {entry.detail && <p className="ov-item-detail">{entry.detail}</p>}
                {(entry.meta || entry.href || entry.rowId || entry.scrollTarget) && (
                  <div className="ov-item-meta">
                    <span className="ov-meta-text">{entry.meta}</span>
                    <span className="ov-item-actions">
                      {entry.todo && (
                        <button type="button" className="issue-todo-btn" onClick={() => selectTab("todo")}>
                          去待填清单（{slotTotal}）→
                        </button>
                      )}
                      {entry.href && id && (
                        <Link className="small" to={entry.href}>
                          去这一章 →
                        </Link>
                      )}
                      {entry.rowId && entry.filter && (
                        <button
                          type="button"
                          className="link-button"
                          onClick={() => openDetails(entry.rowId!, entry.filter!)}
                        >
                          查看明细 ↓
                        </button>
                      )}
                      {entry.assist && (
                        <button
                          type="button"
                          className="ai-fix-btn"
                          disabled={!!assistBusy}
                          onClick={() => void startAssistFix(entry.assist!, entry.key)}
                        >
                          {assistBusy === entry.key ? "AI 生成中…" : "AI 修复"}
                        </button>
                      )}
                      {entry.scrollTarget && (
                        <button type="button" className="link-button" onClick={() => scrollToId(entry.scrollTarget!)}>
                          查看明细 ↓
                        </button>
                      )}
                    </span>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <div id="anonymity-detail">
        <AnonymityPanel
          report={anon}
          loading={anonLoading}
          onRescan={() => void loadAnonymity()}
          tenderId={id}
          onReportChange={setAnon}
          showStats={false}
        />
      </div>

      <div id="duplicates-detail">
        <DuplicatePanel
          report={anon}
          loading={anonLoading}
          tenderId={id}
          onReportChange={setAnon}
        />
      </div>

      <section className="panel review-control">
        <header className="panel-head review-head">
          <div>
            <h2>AI 独立审查</h2>
            <p className="muted small">
              {review?.at
                ? `${review.at} 完成${review.model ? ` · ${review.model}` : ""}，结果已并入下方统一问题清单`
                : "与写作分开上下文，只给修改建议，不改正文；结果会并入下方统一问题清单"}
            </p>
          </div>
          <div className="export-actions">
            {review?.at && findings.length > 0 && (
              <span className="review-stat-pill">
                高 {reviewCounts.high} · 中 {reviewCounts.medium} · 低 {reviewCounts.low}
              </span>
            )}
            <button
              className="primary"
              disabled={reviewLoading || reviewStarting || !!reviewJobId}
              onClick={() => void startReview()}
            >
              {reviewJobId ? "审查中…" : review?.at ? "重新审查" : "开始审查"}
            </button>
          </div>
        </header>
        {reviewJob && reviewRunning && (
          <div className="alert info job-banner review-progress">
            <div className="job-line">
              <span>{reviewJob.status === "pending" ? "等待 worker 领取…" : "正在独立复核成稿"}</span>
              <span className="mono">{reviewJob.progress}%</span>
            </div>
            <div className="progress">
              <div className="bar" style={{ width: `${reviewJob.progress}%` }} />
            </div>
          </div>
        )}
        {review?.stale && (
          <div className="alert info review-stale">
            正文在审查后发生了变更，结果仅供参考，建议重新审查；当前发现仍展示在下方清单中。
          </div>
        )}
        {reviewLoading ? (
          <p className="muted small">正在读取审查结果…</p>
        ) : !review?.at ? (
          <div className="review-empty">
            <strong>还没有审查结果</strong>
            <p className="muted small">
              点击“开始审查”，AI 会通读成稿，从响应深度、逻辑结构、前后一致、空泛套话和台账一致性给出修改建议。
            </p>
          </div>
        ) : findings.length === 0 ? (
          <p className="muted small review-no-findings">
            未发现明显问题。已复核 {review.stats?.sections ?? "—"} 章 /{" "}
            {(review.stats?.chars ?? 0).toLocaleString()} 字
            {review.stats?.batches ? ` · ${review.stats.batches} 批` : ""}。
          </p>
        ) : null}
      </section>

      <section className="panel" id="issues-detail">
        <header className="panel-head">
          <div className="segmented">
            {(
              [
                ["all", "全部", items.length + findings.length],
                ["must_fix", "必须修", stats?.must_fix ?? 0],
                ["ai", "AI 审查", findings.length],
                ["unverifiable", "无法核验", stats?.unverifiable ?? 0],
                ["pass", "通过", stats?.pass_ ?? 0],
              ] as [Filter, string, number][]
            ).map(([key, label, count]) => (
              <button key={key} className={filter === key ? "on" : ""} onClick={() => setFilter(key)}>
                {label} <span>{count}</span>
              </button>
            ))}
          </div>
          <span className="muted small">{resultCount} 条结果</span>
        </header>

        {resultCount === 0 ? (
          <p className="empty">这个分组下没有条目。</p>
        ) : (
          <table className="table issues">
            <thead>
              <tr>
                <th style={{ width: 92 }}>来源</th>
                <th style={{ width: 90 }}>结论</th>
                <th>问题</th>
                <th style={{ width: 300 }}>建议 / 原因</th>
                <th className="num" style={{ width: 76 }}>
                  页码 / 定位
                </th>
              </tr>
            </thead>
            <tbody>
              {filteredFindings.map((f, idx) => {
                const sec = sections.find((s) => s.seq === f.section_seq);
                return (
                  <tr key={`ai-${f.section_seq}-${idx}`} id={`ai-row-${idx}`} className={`review-row ${f.severity}`}>
                    <td>
                      <span className="badge info">AI</span>
                      <div className="muted small">{f.category}</div>
                    </td>
                    <td>
                      <span className={`badge ${SEV_TONE[f.severity] ?? "muted"}`}>
                        {SEV_TEXT[f.severity] ?? f.severity}风险
                      </span>
                    </td>
                    <td>
                      <div className="muted small">
                        第 {f.section_seq} 章{sec ? `《${sec.title}》` : ""}
                      </div>
                      {f.quote && <blockquote className="review-quote">“{f.quote}”</blockquote>}
                      <div>{f.issue}</div>
                    </td>
                    <td className="muted pre">
                      {f.suggestion || "—"}
                      {!review?.stale && id && sec?.strategy === "llm" && (
                        <div>
                          <button
                            type="button"
                            className="ai-fix-btn"
                            disabled={!!assistBusy}
                            onClick={() =>
                              void startAssistFix(
                                {
                                  source_type: "review",
                                  finding_id: f.finding_id,
                                  section_seq: f.section_seq,
                                  quote: f.quote,
                                  issue: f.issue,
                                },
                                `ai-${f.section_seq}-${idx}`,
                              )
                            }
                          >
                            {assistBusy === `ai-${f.section_seq}-${idx}` ? "AI 生成中…" : "AI 修复"}
                          </button>
                        </div>
                      )}
                      {!review?.stale && id && sec && sec.strategy !== "llm" && (
                        <div className="muted small" title="固定模板/原文照录章节由程序生成，AI 只改写模型章节">
                          固定章，仅人工修改
                        </div>
                      )}
                    </td>
                    <td className="num muted">
                      {sec && id ? (
                        <Link className="small" to={`/tenders/${id}/outline?section=${sec.id}`}>
                          去这一章
                        </Link>
                      ) : (
                        "—"
                      )}
                    </td>
                  </tr>
                );
              })}
              {filteredRules.map((i) => (
                <tr key={i.id} id={`issue-row-${i.id}`} className={i.state}>
                  <td className="mono">{i.rule_id}</td>
                  <td>
                    <span className={`badge ${i.state === "pass" ? "ok" : i.state === "must_fix" ? "bad" : "warn"}`}>
                      {STATE_TEXT[i.state] ?? i.state}
                    </span>
                  </td>
                  <td>
                    {i.message}
                    {i.locations && i.locations.length > 0 ? (
                      <details className="issue-locs">
                        <summary>{i.locations.length} 处位置</summary>
                        <ul>
                          {i.locations.map((loc, k) => (
                            <li key={`${loc.section_id}-${k}`}>
                              <div className="loc-head">
                                <span className="small">{secLabel(loc.section_id)}</span>
                                {id && loc.section_id ? (
                                  <Link className="small" to={`/tenders/${id}/outline?section=${loc.section_id}`}>
                                    去这一章
                                  </Link>
                                ) : null}
                              </div>
                              {loc.hint ? (
                                <div className="muted small loc-hint" title={loc.hint}>
                                  {loc.hint}
                                </div>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      </details>
                    ) : null}
                  </td>
                  <td className="muted pre">
                    {i.suggestion || i.reason || "—"}
                    {i.rule_id === "R24" && i.state !== "pass" && slotTotal > 0 && (
                      <div className="r24-actions">
                        <div className="muted small">
                          {previewReady
                            ? `可自动回填 ${previewHigh} 处 · 需人工确认 ${Math.max(slotTotal - previewHigh, 0)} 处`
                            : "正在分析可自动回填项…"}
                        </div>
                        <div>
                          <button type="button" className="issue-todo-btn" onClick={() => selectTab("todo")}>
                            去待填清单（{slotTotal}）→
                          </button>
                          {previewReady && previewHigh > 0 && (
                            <button
                              type="button"
                              className="ai-fix-btn"
                              disabled={applyingFill}
                              onClick={() => void autoFillHigh()}
                            >
                              {applyingFill ? "回填中…" : `一键回填可用项（${previewHigh}）`}
                            </button>
                          )}
                        </div>
                      </div>
                    )}
                    {i.state === "must_fix" && RULE_AI_FIXABLE.has(i.rule_id) && (
                      <div>
                        <button
                          type="button"
                          className="ai-fix-btn"
                          disabled={!!assistBusy}
                          onClick={() =>
                            void startAssistFix(
                              { source_type: "rule", rule_id: i.rule_id },
                              `row-rule-${i.id}`,
                            )
                          }
                        >
                          {assistBusy === `row-rule-${i.id}` ? "AI 生成中…" : "AI 修复"}
                        </button>
                      </div>
                    )}
                  </td>
                  <td className="num muted">
                    {id ? <SourcePageLink tenderId={id} page={i.page} quote={i.message} /> : (i.page ?? "—")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      {assistHistory.filter((p) => p.status !== "discarded").length > 0 && (
        <section className="panel assist-history">
          <header className="panel-head">
            <div>
              <h2>AI 辅助修复记录</h2>
              <p className="muted small">最近 6 条修复建议；已应用的修复会保留章节版本快照，可一键回滚。</p>
            </div>
          </header>
          {assistError && <div className="alert bad">{assistError}</div>}
          <ul className="assist-history-list">
            {assistHistory
              .filter((p) => p.status !== "discarded")
              .map((p) => (
                <li key={p.id}>
                  <div className="assist-history-main">
                    <span className={`badge ${p.status === "applied" ? "ok" : p.status === "rolled_back" ? "muted" : "warn"}`}>
                      {ASSIST_STATUS[p.status] ?? p.status}
                    </span>
                    <strong>
                      第 {p.section_seq} 章《{p.section_title}》
                    </strong>
                    <span className="muted small">{p.issue_title}</span>
                  </div>
                  <div className="assist-history-actions">
                    {p.status === "pending" && (
                      <button type="button" className="ghost small" onClick={() => setAssistProposal(p)}>
                        查看预览
                      </button>
                    )}
                    {p.status === "applied" && (
                      <button
                        type="button"
                        className="ghost small"
                        disabled={!!assistBusy}
                        onClick={() => void rollbackAssist(p)}
                      >
                        {assistBusy === `rollback-${p.id}` ? "回滚中…" : "回滚"}
                      </button>
                    )}
                  </div>
                </li>
              ))}
          </ul>
        </section>
      )}
        </>
      )}

      {tab === "todo" && (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>待填清单</h2>
              <p className="muted small">
                {todos.length ? `还有 ${todos.length} 个空位待填。` : "没有扫描到占位符。"}
              </p>
            </div>
            {id && todos.length > 0 && (
              <div className="export-actions">
                <button className="primary" disabled={filling} onClick={() => void openFillPreview()}>
                  {filling ? "分析中…" : previewHigh > 0 ? `预览并回填（${previewHigh}）` : "预览并回填"}
                </button>
              </div>
            )}
          </header>
          {id && todos.length > 0 && (
            <div className="fill-coverage-card">
              <div className="fc-head">
                <div>
                  <strong>自动回填覆盖率</strong>
                  <span className="muted small">按投标人资料与台账自动匹配</span>
                </div>
                <div className="fc-score">
                  {previewReady ? (
                    <>
                      <strong>{previewHigh}</strong>
                      <span>
                        {" "}
                        / {slotTotal} 处高置信可填
                      </span>
                    </>
                  ) : (
                    <span className="muted small">正在分析可回填项…</span>
                  )}
                </div>
              </div>
              {previewReady && (
                <>
                  <div className="fc-bar" aria-hidden="true">
                    {previewHigh > 0 && <span className="seg high" style={{ width: barPct(previewHigh) }} />}
                    {previewMedium > 0 && (
                      <span className="seg medium" style={{ width: barPct(previewMedium) }} />
                    )}
                    {previewLow > 0 && <span className="seg low" style={{ width: barPct(previewLow) }} />}
                    {previewManual > 0 && (
                      <span className="seg manual" style={{ width: barPct(previewManual) }} />
                    )}
                  </div>
                  <div className="fc-legend">
                    <span><i className="dot high" /> 高置信 <b>{previewHigh}</b></span>
                    <span><i className="dot medium" /> 中置信 <b>{previewMedium}</b></span>
                    <span><i className="dot low" /> 低置信 <b>{previewLow}</b></span>
                    <span><i className="dot manual" /> 需人工 <b>{previewManual}</b></span>
                    <em>覆盖率 {slotTotal > 0 ? Math.round((previewHigh / slotTotal) * 100) : 0}%</em>
                  </div>
                </>
              )}
            </div>
          )}
          {id && (
            <PlaceholderWorkbench
              tenderId={id}
              todos={todos}
              total={todoTotal}
              onRefresh={async () => {
                await refreshAfterFill();
              }}
              onNote={setNote}
            />
          )}
        </section>
      )}

      {tab === "quote" && (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>报价核对</h2>
              <p className="muted small">用于判定 R15 / R16。</p>
            </div>
            <button className="primary" disabled={savingQuote} onClick={() => void saveQuote()}>
              {savingQuote ? "保存中…" : "保存并重算"}
            </button>
          </header>
          <div className="quote-form">
            <label>
              <span>投标总价</span>
              <input
                value={quoteTotal}
                placeholder="如 2980000 或 298 万元"
                onChange={(e) => setQuoteTotal(e.target.value)}
              />
            </label>
            <label className="grow">
              <span>分项报价（每行一项，可写“名称 金额”）</span>
              <textarea
                rows={8}
                value={quoteItems}
                placeholder={"如：\n活动执行费 1200000\n物资采购费 1780000"}
                onChange={(e) => setQuoteItems(e.target.value)}
              />
            </label>
          </div>
        </section>
      )}

      {tab === "tech" && (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>技术参数对照</h2>
              <p className="muted small">
                有负偏离时 R12 报必须修；数值型参数可从绑定的投标人资料产品参数自动回填，手改行不会被覆盖。
              </p>
            </div>
            <div className="export-actions">
              <button
                className="ghost"
                disabled={autoTechBusy || savingTech}
                onClick={() => void autoTech()}
              >
                {autoTechBusy ? "提取中…" : "从采购需求自动生成"}
              </button>
              <button
                className="ghost"
                onClick={() =>
                  setTech((rows) => [
                    ...rows,
                    {
                      item: "",
                      required: "",
                      offered: "",
                      deviation: "none",
                      source: "manual",
                      needs_actual_value: false,
                      product_ref: "",
                    },
                  ])
                }
              >
                添加参数
              </button>
              <button className="primary" disabled={savingTech || autoTechBusy} onClick={() => void saveTech()}>
                {savingTech ? "保存中…" : "保存并重算"}
              </button>
            </div>
          </header>

          <div className="tech-product-bar">
            <div className="tech-product-info">
              <strong>本次拟投产品</strong>
              {techProducts.length === 0 ? (
                <span className="muted small">
                  绑定的投标人资料还没有产品参数，
                  <Link to="/bidder?tab=products">去补充 →</Link>
                </span>
              ) : (
                <span className="muted small">
                  未勾选时使用绑定资料里的全部产品参数；保存匹配不会覆盖手改行。
                </span>
              )}
            </div>
            {techProducts.length > 0 && (
              <div className="tech-product-controls">
                <div className="tech-product-options">
                  {techProducts.map((opt) => (
                    <label className="check-inline" key={opt.key}>
                      <input
                        type="checkbox"
                        checked={selectedTechProducts.includes(opt.key)}
                        onChange={() => toggleTechProduct(opt.key)}
                      />
                      {opt.label}
                    </label>
                  ))}
                </div>
                <button
                  type="button"
                  className="ghost small"
                  disabled={savingTechProducts || autoTechBusy}
                  onClick={() => void applyTechProducts()}
                >
                  {savingTechProducts ? "匹配中…" : "按所选产品匹配回填"}
                </button>
              </div>
            )}
          </div>

          {tech.length > 0 && (
            <div className="tech-summary-row">
              <span className="muted small">
                共 {tech.length} 条 · 已按产品参数匹配 {techMatchedCount} 条 · 待补实际值 {techPendingCount} 条
              </span>
              {techPendingCount > 0 && (
                <label className="check-inline">
                  <input
                    type="checkbox"
                    checked={onlyPendingTech}
                    onChange={(e) => setOnlyPendingTech(e.target.checked)}
                  />
                  只看待补实际值（{techPendingCount}）
                </label>
              )}
            </div>
          )}

          {tech.length === 0 ? (
            <p className="empty">还没有技术参数对照，点「从采购需求自动生成」或「添加参数」录入。</p>
          ) : (
            <div className="table-scroll">
              <table className="table tech-table">
                <thead>
                  <tr>
                    <th>参数项</th>
                    <th>招标要求</th>
                    <th>投标响应</th>
                    <th style={{ width: 130 }}>偏离结论</th>
                    <th style={{ width: 78 }} />
                  </tr>
                </thead>
                <tbody>
                  {tech
                    .map((row, index) => ({ row, index }))
                    .filter(({ row }) => !onlyPendingTech || row.needs_actual_value)
                    .map(({ row, index }) => (
                      <tr key={index}>
                        <td>
                          <input
                            value={row.item}
                            placeholder="如：供水管材"
                            onChange={(e) => patchTech(index, "item", e.target.value)}
                          />
                        </td>
                        <td>
                          <input
                            value={row.required}
                            placeholder="招标文件要求值"
                            onChange={(e) => patchTech(index, "required", e.target.value)}
                          />
                        </td>
                        <td>
                          <input
                            value={row.offered}
                            placeholder="投标响应值"
                            onChange={(e) => patchTech(index, "offered", e.target.value)}
                          />
                          {row.needs_actual_value ? (
                            <span className="badge warn tech-row-note">待补实际值</span>
                          ) : row.source === "profile" && row.product_ref ? (
                            <span className="tech-row-note muted small">已匹配：{row.product_ref}</span>
                          ) : null}
                        </td>
                        <td>
                          <select
                            value={row.deviation}
                            onChange={(e) => patchTech(index, "deviation", e.target.value)}
                          >
                            <option value="none">无偏离</option>
                            <option value="positive">正偏离</option>
                            <option value="negative">负偏离</option>
                            <option value="unknown">待核</option>
                          </select>
                        </td>
                        <td>
                          <button
                            className="ghost small"
                            onClick={() => setTech((rows) => rows.filter((_, i) => i !== index))}
                          >
                            删除
                          </button>
                        </td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {assistProposal && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={(e) => {
            if (e.target === e.currentTarget) void closeAssistModal();
          }}
        >
          <div className="modal-card assist-modal" role="dialog" aria-modal="true" aria-label="AI 辅助修复预览">
            <div className="modal-head">
              <div>
                <p className="eyebrow">AI 辅助修复 · 修改预览</p>
                <h3>
                  第 {assistProposal.section_seq} 章《{assistProposal.section_title}》
                </h3>
              </div>
              <button
                type="button"
                className="ghost small"
                disabled={assistBusy === "apply"}
                onClick={() => void closeAssistModal()}
              >
                关闭
              </button>
            </div>

            <div className="assist-issue">
              <div className="assist-issue-head">
                <span className="badge info">{assistProposal.category}</span>
                <strong>{assistProposal.issue_title}</strong>
              </div>
              <p>{assistProposal.issue_detail}</p>
              {assistProposal.issue_suggestion && (
                <p className="muted small">处理建议：{assistProposal.issue_suggestion}</p>
              )}
              {assistProposal.summary && (
                <p className="assist-summary">
                  <strong>AI 修改说明：</strong>
                  {assistProposal.summary}
                </p>
              )}
            </div>

            {assistError && <div className="alert bad">{assistError}</div>}

            <div className="assist-diff">
              {assistProposal.patches.length > 0 ? (
                assistProposal.patches.map((patch, idx) => (
                  <div className="assist-diff-block" key={idx}>
                    <div className="assist-diff-label">修改前</div>
                    {patch.old_text
                      .split(/\n+/)
                      .filter(Boolean)
                      .map((line, i) => (
                        <p className="assist-diff-del" key={`old-${i}`}>
                          <span>−</span>
                          {line}
                        </p>
                      ))}
                    <div className="assist-diff-label add">修改后</div>
                    {patch.new_text
                      .split(/\n+/)
                      .filter(Boolean)
                      .map((line, i) => (
                        <p className="assist-diff-add" key={`new-${i}`}>
                          <span>＋</span>
                          {line}
                        </p>
                      ))}
                  </div>
                ))
              ) : (
                <div className="assist-diff-block">
                  <div className="assist-diff-label">修改后正文</div>
                  <p className="assist-diff-add">{assistProposal.proposed_body}</p>
                </div>
              )}
            </div>

            {assistProposal.status === "pending" && (
              <div className="assist-modal-actions">
                <span className="muted small">应用后会自动重检规则；AI 审查结果会标记为过期，可重新审查。</span>
                <div className="modal-actions">
                  <button
                    type="button"
                    className="button ghost"
                    disabled={!!assistBusy}
                    onClick={() => void closeAssistModal()}
                  >
                    放弃
                  </button>
                  <button
                    type="button"
                    className="button primary"
                    disabled={!!assistBusy}
                    onClick={() => void applyAssistProposal()}
                  >
                    {assistBusy === "apply" ? "正在应用并重检…" : "应用修改并重检"}
                  </button>
                </div>
              </div>
            )}

            {assistProposal.status === "applied" && (
              <div className="assist-applied-box">
                <div className="alert ok">
                  已应用到第 {assistProposal.section_seq} 章（v{assistProposal.applied_version ?? "—"}），规则检查已刷新。
                </div>
                <div className="modal-actions">
                  <button
                    type="button"
                    className="button ghost"
                    disabled={!!assistBusy}
                    onClick={() => void rollbackAssist(assistProposal)}
                  >
                    {assistBusy === `rollback-${assistProposal.id}` ? "回滚中…" : "撤销本次修复"}
                  </button>
                  <button type="button" className="button primary" onClick={() => void closeAssistModal()}>
                    完成
                  </button>
                </div>
              </div>
            )}

            {assistProposal.status === "rolled_back" && (
              <div className="assist-applied-box">
                <div className="alert info">这次修复已回滚，章节已恢复到修改前版本，并已重新检查。</div>
                <div className="modal-actions">
                  <button type="button" className="button primary" onClick={() => void closeAssistModal()}>
                    完成
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      <FillPreviewModal
        open={previewOpen}
        suggestions={fillPreview}
        total={slotTotal}
        busy={applyingFill}
        error={previewOpen ? error : null}
        onClose={() => {
          if (applyingFill) return;
          setPreviewOpen(false);
          setError(null);
        }}
        onApply={applyFillSelection}
      />
    </div>
  );
}
