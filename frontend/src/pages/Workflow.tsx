import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  api,
  type AgentFinding,
  type AssistFixProposal,
  type AssistFixProposalIn,
  type FixAttempt,
  type WorkflowFindingsOut,
  type WorkflowInterrupt,
  type WorkflowOverview,
  type WorkflowRun,
  type WorkflowTask,
} from "../api";
import TenderHeader from "../components/TenderHeader";
import { useTender } from "../useTender";

const FULL_PHASES: Array<[string, string]> = [
  ["preparing", "准备台账"],
  ["planning", "规划写作"],
  ["writing", "章节写作"],
  ["checking", "规则检查"],
  ["reviewing", "独立审查"],
  ["fixing", "自动修复"],
  ["rechecking", "复核验证"],
  ["routing", "主 Agent 调度"],
  ["finalizing", "定稿"],
];

const IMPROVE_PHASES: Array<[string, string]> = [
  ["preparing", "准备"],
  ["checking", "规则检查"],
  ["reviewing", "独立审查"],
  ["fixing", "自动修复"],
  ["rechecking", "复核验证"],
  ["routing", "主 Agent 调度"],
  ["finalizing", "定稿"],
];

const RUN_STATUS: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  awaiting_user: "等待你处理",
  awaiting_export: "已完成 · 待导出",
  failed: "异常中断",
  cancelled: "已取消",
};

const TASK_STATUS: Record<string, string> = {
  pending: "等待",
  running: "进行中",
  done: "完成",
  failed: "失败",
  skipped: "跳过",
};

const FINDING_STATUS: Record<string, string> = {
  open: "待修复",
  fixing: "修复中",
  fixed_candidate: "已修待复核",
  verified: "已验证通过",
  fixed: "已修复",
  needs_user: "待人工确认",
  accepted: "已接受不改",
  wont_fix: "保留不改",
  rolled_back: "已回滚",
  stale: "已过期",
};

const SEVERITY_LABEL: Record<string, string> = { high: "高风险", medium: "中风险", low: "低风险" };

const FILTERS: Array<{ key: string; label: string }> = [
  { key: "all", label: "全部" },
  { key: "todo", label: "待处理" },
  { key: "fixed_candidate", label: "已修待复核" },
  { key: "verified", label: "已验证" },
  { key: "needs_user", label: "待人工" },
  { key: "closed", label: "不改/接受" },
];

function statusTone(status: string): string {
  if (["verified", "fixed", "done", "awaiting_export"].includes(status)) return "ok";
  if (["needs_user", "failed", "rolled_back", "stale"].includes(status)) return "bad";
  if (["fixed_candidate", "running", "awaiting_user", "open", "fixing"].includes(status)) return "warn";
  if (["wont_fix", "accepted", "cancelled", "pending", "skipped"].includes(status)) return "muted";
  return "info";
}

function runStatusTone(status: string): string {
  if (status === "awaiting_export") return "ok";
  if (status === "failed" || status === "cancelled") return "bad";
  if (status === "awaiting_user") return "warn";
  if (status === "running") return "info";
  return "muted";
}

function matchFilter(f: AgentFinding, key: string): boolean {
  if (key === "all") return true;
  if (key === "todo") return ["open", "fixing"].includes(f.status);
  if (key === "fixed_candidate") return f.status === "fixed_candidate";
  if (key === "verified") return ["verified", "fixed"].includes(f.status);
  if (key === "needs_user") return f.status === "needs_user";
  if (key === "closed") return ["accepted", "wont_fix"].includes(f.status);
  return true;
}

function asList<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function fmtClock(iso: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso.slice(0, 19).replace("T", " ");
  return date.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function fmtDateTime(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso.slice(0, 16).replace("T", " ");
  return date.toLocaleString("zh-CN", { hour12: false, month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}

export default function Workflow() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { tender, reload: reloadTender } = useTender(id);
  const [overview, setOverview] = useState<WorkflowOverview | null>(null);
  const [findings, setFindings] = useState<WorkflowFindingsOut | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [severityFilter, setSeverityFilter] = useState("all");
  const [openAttempts, setOpenAttempts] = useState<Record<string, boolean>>({});
  const [historyQ, setHistoryQ] = useState("");
  const [historyItems, setHistoryItems] = useState<
    Array<{ ref: string; kind: string; summary: string; created_at: string | null }>
  >([]);
  const [historyBusy, setHistoryBusy] = useState(false);
  const [quoteTotal, setQuoteTotal] = useState("");
  const [quoteItems, setQuoteItems] = useState("");
  const [quoteBusy, setQuoteBusy] = useState(false);
  const [quoteSaved, setQuoteSaved] = useState(false);
  const [assistProposal, setAssistProposal] = useState<AssistFixProposal | null>(null);
  const [assistBusy, setAssistBusy] = useState<string | null>(null);
  const [assistError, setAssistError] = useState<string | null>(null);

  async function startAiFix(finding: AgentFinding) {
    if (!id || assistBusy) return;
    const key = `assist-${finding.id}`;
    setAssistBusy(key);
    setAssistError(null);
    try {
      const payload: AssistFixProposalIn =
        finding.source === "rule"
          ? { source_type: "rule", rule_id: finding.rule_id || undefined, finding_id: finding.id }
          : {
              source_type: "review",
              finding_id: finding.id,
              section_seq: finding.section_seq,
              quote: finding.quote,
              issue: finding.issue,
            };
      const proposal = await api.createAssistFix(id, payload);
      setAssistProposal(proposal);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setAssistBusy(null);
    }
  }

  async function applyAssist() {
    if (!id || !assistProposal || assistBusy) return;
    setAssistBusy("apply");
    setAssistError(null);
    try {
      const next = await api.applyAssistFix(id, assistProposal.id);
      setAssistProposal(next);
      await load(true);
    } catch (e) {
      setAssistError((e as Error).message);
    } finally {
      setAssistBusy(null);
    }
  }

  async function discardAssist() {
    if (!id || !assistProposal || assistBusy) return;
    setAssistBusy("discard");
    try {
      if (assistProposal.status === "pending") await api.discardAssistFix(id, assistProposal.id);
    } catch {
      /* 忽略放弃失败 */
    } finally {
      setAssistProposal(null);
      setAssistError(null);
      setAssistBusy(null);
    }
  }

  async function rollbackAssist() {
    if (!id || !assistProposal || assistBusy) return;
    setAssistBusy("rollback");
    setAssistError(null);
    try {
      const next = await api.rollbackAssistFix(id, assistProposal.id);
      setAssistProposal(next);
      await load(true);
    } catch (e) {
      setAssistError((e as Error).message);
    } finally {
      setAssistBusy(null);
    }
  }

  useEffect(() => {
    if (!id) return;
    let cancelled = false;
    api
      .quote(id)
      .then((q) => {
        if (cancelled) return;
        setQuoteTotal(q.total || "");
        setQuoteItems((q.items || []).join("\n"));
      })
      .catch(() => {
        if (!cancelled) {
          setQuoteTotal("");
          setQuoteItems("");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  async function saveQuote() {
    if (!id || quoteBusy) return;
    setQuoteBusy(true);
    setError(null);
    try {
      const q = await api.saveQuote(
        id,
        quoteTotal,
        quoteItems.split(/\r?\n/).map((line) => line.trim()).filter(Boolean),
      );
      setQuoteTotal(q.total || "");
      setQuoteItems((q.items || []).join("\n"));
      setQuoteSaved(true);
      reloadTender();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setQuoteBusy(false);
    }
  }

  const load = useCallback(
    async (silent = false) => {
      if (!id) return;
      try {
        const next = await api.workflowOverview(id);
        setOverview(next);
        const target = next.active ?? next.latest;
        if (target) {
          const fs = await api.workflowFindings(target.id);
          setFindings(fs);
        } else {
          setFindings(null);
        }
        if (!silent) setError(null);
      } catch (e) {
        if (!silent) setError((e as Error).message);
      } finally {
        if (!silent) setLoading(false);
      }
    },
    [id],
  );

  useEffect(() => {
    setLoading(true);
    setHistoryItems([]);
    setHistoryQ("");
    setStatusFilter("all");
    setSeverityFilter("all");
    void load();
  }, [id, load]);

  const run: WorkflowRun | null = overview?.active ?? overview?.latest ?? null;
  const active = overview?.active ?? null;
  const live = Boolean(active && ["queued", "running"].includes(active.status));

  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => void load(true), 1500);
    return () => window.clearInterval(timer);
  }, [live, load]);

  const counts = run?.finding_counts ?? null;
  const blockingNeedsUser = useMemo(
    () =>
      (findings?.findings ?? []).filter(
        (f) => f.status === "needs_user" && ["high", "medium"].includes(f.severity),
      ).length,
    [findings],
  );

  const sortedFindings = useMemo(() => {
    const rank: Record<string, number> = {
      open: 0,
      fixing: 1,
      needs_user: 2,
      fixed_candidate: 3,
      rolled_back: 4,
      verified: 5,
      fixed: 5,
      accepted: 6,
      wont_fix: 6,
    };
    const sevRank: Record<string, number> = { high: 0, medium: 1, low: 2 };
    return [...(findings?.findings ?? [])]
      .filter((f) => matchFilter(f, statusFilter))
      .filter((f) => severityFilter === "all" || f.severity === severityFilter)
      .sort(
        (a, b) =>
          (rank[a.status] ?? 9) - (rank[b.status] ?? 9) ||
          (sevRank[a.severity] ?? 9) - (sevRank[b.severity] ?? 9) ||
          a.section_seq - b.section_seq,
      );
  }, [findings, statusFilter, severityFilter]);

  async function startWorkflow(mode: "full" | "improve") {
    if (!id || busy) return;
    setError(null);
    if (mode === "full" && tender && tender.counts.sections > 0) {
      const ok = window.confirm(
        `当前已有 ${tender.counts.sections} 章草稿。全 AI 自动写标会重写模型写作章节（旧版本保留快照，可回滚）。\n\n确认开始？`,
      );
      if (!ok) return;
    }
    if (mode === "improve" && (!tender || tender.counts.sections === 0)) {
      setError("当前项目还没有正文，先用全 AI 自动写标或 AI 辅助写标生成草稿");
      return;
    }
    setBusy(`start-${mode}`);
    try {
      await api.startWorkflow(id, mode, true);
      reloadTender();
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function resume(action: "continue" | "cancel") {
    if (!run || !run.interrupt || busy) return;
    const intr = run.interrupt;
    setError(null);
    if (action === "continue" && intr.kind === "finding_needs_user") {
      const staleCase = intr.payload && (intr.payload as Record<string, unknown>).reason === "stale_version";
      if (!staleCase && blockingNeedsUser > 0) {
        setError(`还有 ${blockingNeedsUser} 条中/高风险问题待人工确认：请逐条点「接受不改」或到正文里手动修改后再继续。`);
        return;
      }
    }
    if (action === "cancel") {
      if (!window.confirm("停止 AI 自动处理并保留当前稿件？")) return;
    }
    setBusy(`resume-${action}`);
    try {
      await api.workflowResume(run.id, action, intr.id);
      reloadTender();
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function cancelRun() {
    if (!run || busy) return;
    if (!window.confirm("取消当前 AI 自动处理？当前稿件和修复记录会保留。")) return;
    setBusy("cancel");
    setError(null);
    try {
      await api.workflowCancel(run.id);
      reloadTender();
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function acceptFinding(finding: AgentFinding) {
    if (busy) return;
    if (!window.confirm(`接受不改这条审查问题？\n\n第 ${finding.section_seq} 章：${finding.issue}`)) return;
    setBusy(`accept-${finding.id}`);
    setError(null);
    try {
      await api.acceptFinding(finding.id, "用户确认接受不改");
      await load(true);
      reloadTender();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function retryFinding(finding: AgentFinding) {
    if (busy) return;
    setBusy(`retry-${finding.id}`);
    setError(null);
    try {
      await api.retryFinding(finding.id);
      await load(true);
      reloadTender();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function rollbackAttempt(attempt: FixAttempt, finding: AgentFinding) {
    if (busy) return;
    if (
      !window.confirm(
        `回滚第 ${finding.section_seq} 章的这次自动修复？\n正文会恢复到修复前版本，这条问题重新打开。`,
      )
    ) {
      return;
    }
    setBusy(`rollback-${attempt.id}`);
    setError(null);
    try {
      await api.rollbackAttempt(attempt.id);
      await load(true);
      reloadTender();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function searchHistory() {
    if (!run || historyBusy) return;
    setHistoryBusy(true);
    try {
      const res = await api.searchWorkflowHistory(run.id, historyQ.trim());
      setHistoryItems(res.items);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setHistoryBusy(false);
    }
  }

  const quotePanel = (
    <section className="panel wf-quote">
      <header className="panel-head">
        <div>
          <h2>报价信息</h2>
          <p className="muted small">
            用于自动回填开标一览表和分项报价表；保存后再运行 AI 自动处理，定稿时会自动填入。
          </p>
        </div>
        <button className="primary" disabled={quoteBusy} onClick={() => void saveQuote()}>
          {quoteBusy ? "保存中…" : quoteSaved ? "已保存" : "保存报价"}
        </button>
      </header>
      <div className="quote-form">
        <label>
          <span>投标总价</span>
          <input
            value={quoteTotal}
            placeholder="如 2980000 或 298 万元"
            onChange={(e) => {
              setQuoteTotal(e.target.value);
              setQuoteSaved(false);
            }}
          />
        </label>
        <label className="grow">
          <span>分项报价（每行一项，可写“名称 金额”）</span>
          <textarea
            rows={8}
            value={quoteItems}
            placeholder={"如：\n物资采购费 2400000\n仓储与配送费 300000"}
            onChange={(e) => {
              setQuoteItems(e.target.value);
              setQuoteSaved(false);
            }}
          />
        </label>
      </div>
    </section>
  );

  if (loading && !overview) {
    return (
      <div className="page wf-page">
        <TenderHeader tender={tender} active="workflow" />
        <p className="empty">正在读取 AI 自动处理记录…</p>
      </div>
    );
  }

  if (!run) {
    return (
      <div className="page wf-page">
        <TenderHeader tender={tender} active="workflow" />
        {error && <div className="alert bad">{error}</div>}
        {quotePanel}
        <section className="panel wf-empty">
          <p className="eyebrow">AI 自动处理</p>
          <h2>还没有运行过 AI 自动处理</h2>
          <p className="muted">
            全 AI 自动写标会按大纲重写模型章节，再自动做规则检查与独立审查，修复可自动处理的规则问题与审查建议并复核；
            自动修复全部可修项会保留现有正文，只处理尚未解决的问题（含规则必须修项与审查 findings）。签章、报价、缺资料等问题会标成「需补资料 / 人工处理」。
          </p>
          <div className="wf-empty-actions">
            <button className="button primary" disabled={Boolean(busy)} onClick={() => void startWorkflow("full")}>
              {busy === "start-full" ? "正在启动…" : "全 AI 自动写标"}
            </button>
            <button
              className="button ghost"
              disabled={Boolean(busy) || !tender || tender.counts.sections === 0}
              onClick={() => void startWorkflow("improve")}
              title="保留现有正文，只处理尚未解决的规则问题与审查建议"
            >
              {busy === "start-improve" ? "正在启动…" : "自动修复全部可修项"}
            </button>
            <button className="button ghost" onClick={() => navigate(`/tenders/${id}/overview`)}>
              返回项目总览
            </button>
          </div>
        </section>
      </div>
    );
  }

  const phases = run.mode === "improve" ? IMPROVE_PHASES : FULL_PHASES;
  const phaseIdx = phases.findIndex(([key]) => key === run.phase);
  const finishedOk = run.status === "awaiting_export";
  const taskTotal = run.task_counts.total;
  const taskDone = run.task_counts.done + run.task_counts.failed + run.task_counts.skipped;
  const taskPct = taskTotal ? Math.round((taskDone / taskTotal) * 100) : 0;
  const usage = run.usage ?? {};
  const tokens = Number(usage.prompt_tokens ?? 0) + Number(usage.completion_tokens ?? 0);
  const maxTokens = Number(run.budget.max_tokens ?? 300000) || 300000;
  const tokenPct = Math.min(100, Math.round((tokens / maxTokens) * 100));
  const calls = Number(usage.calls ?? 0);
  const maxCalls = Number(run.budget.max_llm_calls ?? 120) || 120;
  const writeTasks = (run.tasks ?? []).filter((t) => t.task_type === "write_section");
  const fixTasks = (run.tasks ?? []).filter((t) => t.task_type === "fix");
  const canActOnFindings = !live && !run.interrupt;
  const events = [...(run.events ?? [])].reverse();
  const interrupt: WorkflowInterrupt | null = run.interrupt;
  const payload = (interrupt?.payload ?? {}) as Record<string, unknown>;

  return (
    <div className="page wf-page">
      <TenderHeader tender={tender} active="workflow" />
      {error && (
        <div className="alert bad" role="alert">
          {error}
        </div>
      )}

      {quotePanel}

      <section className="panel wf-top">
        <div className="wf-top-main">
          <div>
            <p className="eyebrow">{run.mode === "improve" ? "自动修复全部可修项" : "全 AI 自动写标"}</p>
            <h2 className="wf-title">
              <span className={`badge ${runStatusTone(run.status)}`}>{RUN_STATUS[run.status] ?? run.status}</span>
              <span className="muted wf-phase-label">{phases.find(([k]) => k === run.phase)?.[1] ?? run.phase}</span>
              <small className="muted">
                第 {run.iteration}/{run.max_iterations} 轮修复 · 更新于 {fmtDateTime(run.updated_at)}
              </small>
            </h2>
            <p className="wf-summary">{run.summary || "流程准备中…"}</p>
          </div>
          <div className="wf-top-actions">
            {run.status === "awaiting_export" && (
              <>
                <Link className="button primary" to={`/tenders/${id}/export`}>
                  去导出
                </Link>
                <Link className="button ghost" to={`/tenders/${id}/check`}>
                  查看检查
                </Link>
              </>
            )}
            {active && ["queued", "running"].includes(active.status) && (
              <button className="button ghost danger" disabled={Boolean(busy)} onClick={() => void cancelRun()}>
                {busy === "cancel" ? "正在取消…" : "取消流程"}
              </button>
            )}
            {!active && (
              <>
                <button
                  className="button primary"
                  disabled={Boolean(busy)}
                  onClick={() => void startWorkflow("improve")}
                  title="保留现有正文，只处理尚未解决的规则问题与审查建议"
                >
                  {busy === "start-improve" ? "正在启动…" : "自动修复全部可修项"}
                </button>
                <Link className="button ghost" to={`/tenders/${id}/overview`}>
                  项目总览
                </Link>
              </>
            )}
          </div>
        </div>

        <ol className="wf-phases" aria-label="流程阶段">
          {phases.map(([key, label], idx) => {
            const state = finishedOk || (phaseIdx >= 0 && idx < phaseIdx) ? "done" : idx === phaseIdx ? "active" : "todo";
            const failedHere = idx === phaseIdx && ["failed", "cancelled"].includes(run.status);
            return (
              <li
                key={key}
                className={`wf-phase ${state}${failedHere ? " error" : ""}${interrupt && idx === phaseIdx ? " paused" : ""}`}
              >
                <span className="wf-phase-dot">{state === "done" ? "✓" : idx + 1}</span>
                <strong>{label}</strong>
              </li>
            );
          })}
        </ol>

        {active && ["queued", "running"].includes(active.status) && (
          <div className="wf-live-line">
            <span className="wf-pulse" aria-hidden="true" />
            主控运行中，页面每 1.5 秒自动刷新任务与 finding 台账
          </div>
        )}
      </section>

      {interrupt && (
        <section className="panel wf-interrupt" role="alert">
          <div className="wf-interrupt-head">
            <div>
              <p className="eyebrow">需要你处理</p>
              <h3>{interrupt.title}</h3>
            </div>
            <span className="badge warn">流程已暂停</span>
          </div>
          <p className="wf-interrupt-msg">{interrupt.message}</p>

          {interrupt.kind === "finding_needs_user" && payload.reason !== "stale_version" && (
            <div className="wf-interrupt-list">
              {asList<{ id: string; section_seq: number; severity: string; issue: string; suggestion?: string }>(
                payload.findings,
              ).map((item) => {
                const real = findings?.findings.find((f) => f.id === item.id);
                const closed = real ? ["accepted", "verified", "fixed", "wont_fix"].includes(real.status) : false;
                return (
                  <div key={item.id} className={`wf-interrupt-item${closed ? " closed" : ""}`}>
                    <div>
                      <span className={`badge ${item.severity === "high" ? "bad" : item.severity === "medium" ? "warn" : "muted"}`}>
                        {SEVERITY_LABEL[item.severity] ?? item.severity}
                      </span>
                      {real && <span className="badge info">{real.source === "rule" ? "规则检查" : "独立审查"}</span>}
                      <strong>第 {item.section_seq} 章</strong>
                      <span>{item.issue}</span>
                    </div>
                    {!closed && real && (
                      <div className="wf-interrupt-item-actions">
                        <button
                          className="button ghost small"
                          disabled={Boolean(busy)}
                          onClick={() => void acceptFinding(real)}
                        >
                          接受不改
                        </button>
                        <Link className="small" to={`/tenders/${id}/outline?seq=${item.section_seq}`}>
                          去正文修改
                        </Link>
                      </div>
                    )}
                    {closed && <span className="badge muted">已处理</span>}
                  </div>
                );
              })}
            </div>
          )}

          {interrupt.kind === "rule_blockers" && (
            <div className="wf-interrupt-list">
              {asList<{ rule_id: string; message: string; reason?: string }>(payload.issues).map((item, idx) => (
                <div key={`${item.rule_id}-${idx}`} className="wf-interrupt-item">
                  <div>
                    <strong>{item.rule_id}</strong>
                    <span>{item.message}</span>
                    {item.reason && <small className="muted">{item.reason}</small>}
                  </div>
                </div>
              ))}
              <Link className="small" to={`/tenders/${id}/check`}>
                去检查与修复页查看全部规则问题 →
              </Link>
            </div>
          )}

          {interrupt.kind === "missing_bidder_info" && (
            <div className="wf-interrupt-list">
              {asList<string>(payload.missing_fields).length > 0 && (
                <p>
                  资料为空：<strong>{asList<string>(payload.missing_fields).join("、")}</strong>
                  <Link className="small" to="/bidder">
                    {" "}
                    去补充投标人资料 →
                  </Link>
                </p>
              )}
              {asList<{ section_seq?: number; title?: string; pattern?: string; excerpt?: string }>(payload.items).map(
                (item, idx) => (
                  <div key={`${item.section_seq}-${idx}`} className="wf-interrupt-item">
                    <div>
                      <strong>第 {item.section_seq} 章{item.title ? `《${item.title}》` : ""}</strong>
                      <span className="mono">{item.pattern}</span>
                      {item.excerpt && <small className="muted">{item.excerpt}</small>}
                    </div>
                  </div>
                ),
              )}
              <Link className="small" to={`/tenders/${id}/outline`}>
                去大纲与正文补充 →
              </Link>
            </div>
          )}

          {interrupt.kind === "ocr_required" && (
            <p>
              <Link className="button ghost small" to={`/tenders/${id}/facts`}>
                去读标要求页处理 OCR →
              </Link>
            </p>
          )}

          {interrupt.kind === "max_iterations" && asList<{ id: string; section_seq: number; issue: string }>(payload.open_findings).length > 0 && (
            <div className="wf-interrupt-list">
              {asList<{ id: string; section_seq: number; severity?: string; issue: string }>(payload.open_findings).map(
                (item) => (
                  <div key={item.id} className="wf-interrupt-item">
                    <div>
                      <strong>第 {item.section_seq} 章</strong>
                      <span>{item.issue}</span>
                    </div>
                  </div>
                ),
              )}
            </div>
          )}

          <div className="wf-interrupt-actions">
            {(interrupt.options ?? []).map((opt) => {
              const isContinue = opt.action === "continue";
              const disabled =
                Boolean(busy) ||
                (isContinue && interrupt.kind === "finding_needs_user" && payload.reason !== "stale_version" && blockingNeedsUser > 0);
              return (
                <button
                  key={opt.action}
                  className={`button ${isContinue ? "primary" : "ghost"}`}
                  disabled={disabled}
                  onClick={() => void resume(opt.action === "cancel" ? "cancel" : "continue")}
                >
                  {busy === `resume-${opt.action === "cancel" ? "cancel" : "continue"}` ? "处理中…" : opt.label}
                </button>
              );
            })}
          </div>
        </section>
      )}

      <section className="wf-stats">
        <div className="wf-stat">
          <small>可自动修复</small>
          <strong>{counts?.open ?? 0}</strong>
          <em>高 {counts?.high_open ?? 0} · 中 {counts?.medium_open ?? 0}</em>
        </div>
        <div className={`wf-stat ${(counts?.needs_user ?? 0) > 0 ? "warn" : ""}`}>
          <small>待人工确认</small>
          <strong>{counts?.needs_user ?? 0}</strong>
          <em>不适合自动修改</em>
        </div>
        <div className="wf-stat ok">
          <small>已验证通过</small>
          <strong>{(counts?.verified ?? 0) + (counts?.fixed ?? 0)}</strong>
          <em>复审未再出现</em>
        </div>
        <div className="wf-stat">
          <small>保留不改</small>
          <strong>{(counts?.wont_fix ?? 0) + (counts?.accepted ?? 0)}</strong>
          <em>低风险 / 用户接受</em>
        </div>
        <div className="wf-stat">
          <small>子任务进度</small>
          <strong>
            {taskDone}/{taskTotal}
          </strong>
          <div className="progress">
            <div className="bar" style={{ width: `${Math.max(taskPct, taskTotal ? 2 : 0)}%` }} />
          </div>
          <em>共 {taskTotal} 个子任务</em>
        </div>
      </section>

      <div className="wf-grid">
        <div className="wf-col-main">
          <section className="panel wf-panel">
            <header className="wf-panel-head">
              <div>
                <h3>章节写作</h3>
                <span className="muted small">每章独立上下文、共享台账；写完后统一检查</span>
              </div>
              <span className="badge muted">{writeTasks.length} 章</span>
            </header>
            {writeTasks.length === 0 ? (
              <p className="empty">还没有写作任务（improve 模式保留现有正文，不重写章节）。</p>
            ) : (
              <div className="wf-task-grid">
                {writeTasks.map((task) => (
                  <TaskCard key={task.id} task={task} />
                ))}
              </div>
            )}
          </section>

          {fixTasks.length > 0 && (
            <section className="panel wf-panel">
              <header className="wf-panel-head">
                <div>
                  <h3>修复子任务</h3>
                  <span className="muted small">修复子 Agent 消费 finding，产出补丁并校验后落库</span>
                </div>
                <span className="badge muted">{fixTasks.length} 次</span>
              </header>
              <div className="wf-fix-list">
                {fixTasks.map((task) => (
                  <TaskCard key={task.id} task={task} compact />
                ))}
              </div>
            </section>
          )}

          <section className="panel wf-panel">
            <header className="wf-panel-head">
              <div>
                <h3>问题台账</h3>
                <span className="muted small">规则必须修（可修项 + 需补资料/人工）与独立审查 findings 统一入账，跨轮去重、验证后关闭</span>
              </div>
              <span className="badge muted">{findings?.findings.length ?? 0} 条</span>
            </header>
            <div className="wf-filters">
              <div className="wf-filter-group" role="tablist" aria-label="按状态筛选">
                {FILTERS.map((item) => (
                  <button
                    key={item.key}
                    type="button"
                    role="tab"
                    aria-selected={statusFilter === item.key}
                    className={`wf-filter${statusFilter === item.key ? " active" : ""}`}
                    onClick={() => setStatusFilter(item.key)}
                  >
                    {item.label}
                  </button>
                ))}
              </div>
              <select
                className="wf-select"
                value={severityFilter}
                onChange={(e) => setSeverityFilter(e.target.value)}
                aria-label="按严重度筛选"
              >
                <option value="all">全部严重度</option>
                <option value="high">高风险</option>
                <option value="medium">中风险</option>
                <option value="low">低风险</option>
              </select>
            </div>

            {sortedFindings.length === 0 ? (
              <p className="empty">
                {findings?.findings.length ? "当前筛选条件下没有问题。" : "规则检查与独立审查还没有产出问题，或者流程还在准备工作。"}
              </p>
            ) : (
              <div className="wf-finding-list">
                {sortedFindings.map((finding) => {
                  const showAttempts = Boolean(openAttempts[finding.id]) || finding.status === "fixed_candidate";
                  return (
                    <article key={finding.id} className={`wf-finding sev-${finding.severity}`}>
                      <header className="wf-finding-head">
                        <div className="wf-finding-tags">
                          <span className={`badge ${finding.severity === "high" ? "bad" : finding.severity === "medium" ? "warn" : "muted"}`}>
                            {SEVERITY_LABEL[finding.severity] ?? finding.severity}
                          </span>
                          <span className="badge info">{finding.category}</span>
                          <span className="badge muted">{finding.source === "rule" ? "规则检查" : "独立审查"}</span>
                          <span className={`badge ${statusTone(finding.status)}`}>
                            {FINDING_STATUS[finding.status] ?? finding.status}
                          </span>
                          <button
                            type="button"
                            className="wf-chapter-link"
                            onClick={() => navigate(`/tenders/${id}/outline?seq=${finding.section_seq}`)}
                            title="打开对应章节"
                          >
                            第 {finding.section_seq} 章 · {finding.section_title || "未命名"}
                          </button>
                        </div>
                        <div className="wf-finding-meta">
                          <span className="chip muted">{finding.auto_fixable ? "可自动修复" : "不自动改"}</span>
                          <span className="chip muted">
                            尝试 {finding.attempt_count}/{finding.max_attempts}
                          </span>
                          <span className="muted small">第 {finding.first_seen_iteration} 轮发现</span>
                        </div>
                      </header>

                      {finding.quote && <blockquote className="wf-quote">{finding.quote}</blockquote>}
                      <div className="wf-finding-body">
                        <p>
                          <strong>问题：</strong>
                          {finding.issue}
                        </p>
                        {finding.suggestion && (
                          <p>
                            <strong>建议：</strong>
                            {finding.suggestion}
                          </p>
                        )}
                      </div>

                      <div className="wf-finding-actions">
                        {!["verified", "fixed", "wont_fix", "accepted"].includes(finding.status) &&
                          (finding.source !== "rule" || finding.rule_id) && (
                            <button
                              type="button"
                              className="ai-fix-btn"
                              disabled={Boolean(assistBusy) || Boolean(busy)}
                              onClick={() => void startAiFix(finding)}
                            >
                              {assistBusy === `assist-${finding.id}` ? "AI 生成中…" : "AI 修复"}
                            </button>
                          )}
                        {!["verified", "fixed", "wont_fix", "accepted"].includes(finding.status) && (
                          <button
                            className="button ghost small"
                            disabled={Boolean(busy)}
                            onClick={() => void acceptFinding(finding)}
                          >
                            接受不改
                          </button>
                        )}
                        {finding.auto_fixable &&
                          ["needs_user", "rolled_back", "accepted", "open"].includes(finding.status) &&
                          canActOnFindings && (
                            <button
                              className="button ghost small"
                              disabled={Boolean(busy)}
                              onClick={() => void retryFinding(finding)}
                            >
                              {busy === `retry-${finding.id}` ? "提交中…" : "重试修复"}
                            </button>
                          )}
                        {finding.attempts_list.length > 0 && (
                          <button
                            type="button"
                            className="link"
                            onClick={() =>
                              setOpenAttempts((prev) => ({ ...prev, [finding.id]: !prev[finding.id] }))
                            }
                          >
                            {showAttempts ? "收起修复尝试" : `查看修复尝试（${finding.attempts_list.length}）`}
                          </button>
                        )}
                      </div>

                      {showAttempts && finding.attempts_list.length > 0 && (
                        <div className="wf-attempts">
                          {finding.attempts_list.map((attempt) => {
                            const diff = attempt.diff ?? {};
                            const patches = diff.patches ?? [];
                            const canRollback =
                              ["applied", "verified"].includes(attempt.status) && canActOnFindings;
                            return (
                              <div key={attempt.id} className="wf-attempt">
                                <div className="wf-attempt-head">
                                  <span className={`badge ${statusTone(attempt.status)}`}>
                                    {attempt.status === "applied"
                                      ? "已应用 · 待复核"
                                      : attempt.status === "verified"
                                        ? "复核通过"
                                        : attempt.status === "rejected"
                                          ? "未通过校验"
                                          : attempt.status === "rolled_back"
                                            ? "已回滚"
                                            : attempt.status}
                                  </span>
                                  <span className="chip muted">
                                    {attempt.action === "patch" ? "局部补丁" : attempt.action === "rewrite_section" ? "整节重写" : attempt.action}
                                  </span>
                                  <span className="muted small">
                                    v{attempt.before_version}
                                    {attempt.after_version ? ` → v${attempt.after_version}` : ""} · {fmtDateTime(attempt.created_at)}
                                  </span>
                                  {canRollback && (
                                    <button
                                      className="button ghost small"
                                      disabled={Boolean(busy)}
                                      onClick={() => void rollbackAttempt(attempt, finding)}
                                    >
                                      {busy === `rollback-${attempt.id}` ? "回滚中…" : "回滚此修复"}
                                    </button>
                                  )}
                                </div>
                                {diff.summary && <p className="wf-attempt-summary">{diff.summary}</p>}
                                {attempt.reason && <p className="wf-attempt-reason">{attempt.reason}</p>}
                                {patches.length > 0 && (
                                  <div className="wf-diff-list">
                                    {patches.map((patch, idx) => (
                                      <div key={idx} className="wf-diff">
                                        <div className="wf-diff-old">
                                          <span>-</span>
                                          <p>{patch.old_text}</p>
                                        </div>
                                        <div className="wf-diff-new">
                                          <span>+</span>
                                          <p>{patch.new_text}</p>
                                        </div>
                                      </div>
                                    ))}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>

        <aside className="wf-col-side">
          <section className="panel wf-panel wf-context">
            <header className="wf-panel-head">
              <div>
                <h3>上下文与预算</h3>
                <span className="muted small">工作记忆摘要 · 不存权威事实</span>
              </div>
            </header>
            <div className="wf-usage">
              <div>
                <small>Token 用量</small>
                <strong>
                  {tokens.toLocaleString()} <em>/ {maxTokens.toLocaleString()}</em>
                </strong>
                <div className="progress">
                  <div className={`bar${tokenPct >= 80 ? " warn" : ""}`} style={{ width: `${Math.max(tokenPct, 1)}%` }} />
                </div>
              </div>
              <div>
                <small>模型调用</small>
                <strong>
                  {calls} <em>/ {maxCalls}</em>
                </strong>
                <em>累计 {Math.round(Number(usage.ms ?? 0) / 1000)} 秒</em>
              </div>
            </div>
            <div className="wf-memory-block">
              <small className="muted">工作记忆</small>
              <pre className="wf-memory">{run.state?.working_memory || "流程启动后会在这里持续压缩更新工作记忆。"}</pre>
            </div>
            <div className="wf-history">
              <div className="wf-history-row">
                <input
                  value={historyQ}
                  onChange={(e) => setHistoryQ(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void searchHistory();
                  }}
                  placeholder="检索压缩历史：如 第 5 章 / 审查 / 修复"
                />
                <button className="button ghost small" disabled={historyBusy} onClick={() => void searchHistory()}>
                  {historyBusy ? "检索中…" : "检索"}
                </button>
              </div>
              {historyItems.length > 0 && (
                <ul className="wf-history-list">
                  {historyItems.map((item) => (
                    <li key={item.ref}>
                      <span className="chip muted">{item.kind}</span>
                      <span>{item.summary}</span>
                    </li>
                  ))}
                </ul>
              )}
              {historyItems.length === 0 && historyQ && (
                <p className="muted small">还没有检索结果，点「检索」从本轮记忆摘要里找回内容。</p>
              )}
            </div>
          </section>

          <section className="panel wf-panel">
            <header className="wf-panel-head">
              <div>
                <h3>运行记录</h3>
                <span className="muted small">主控事件流（最近 {run.events?.length ?? 0} 条）</span>
              </div>
            </header>
            {events.length === 0 ? (
              <p className="empty">还没有运行记录。</p>
            ) : (
              <ul className="wf-events">
                {events.map((event) => (
                  <li key={event.seq} className={`wf-event lvl-${event.level}`}>
                    <span className="wf-event-time">{fmtClock(event.created_at)}</span>
                    <span className="wf-event-dot" aria-hidden="true" />
                    <span className="wf-event-text">{event.message}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </aside>
      </div>

      {assistProposal && (
        <div
          className="modal-backdrop"
          role="presentation"
          onClick={(e) => {
            if (e.target === e.currentTarget && assistBusy !== "apply") void discardAssist();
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
                onClick={() => void discardAssist()}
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
                    <p className="assist-diff-del">{patch.old_text}</p>
                    <div className="assist-diff-label add">修改后</div>
                    <p className="assist-diff-add">{patch.new_text}</p>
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
                <button
                  type="button"
                  className="button ghost"
                  disabled={!!assistBusy}
                  onClick={() => void discardAssist()}
                >
                  放弃
                </button>
                <button
                  type="button"
                  className="button primary"
                  disabled={!!assistBusy}
                  onClick={() => void applyAssist()}
                >
                  {assistBusy === "apply" ? "正在应用并重检…" : "应用修改并重检"}
                </button>
              </div>
            )}
            {assistProposal.status === "applied" && (
              <div className="assist-applied-box">
                <span>已应用到第 {assistProposal.section_seq} 章，规则检查已刷新，流程可继续复核。</span>
                <button
                  type="button"
                  className="button ghost small"
                  disabled={!!assistBusy}
                  onClick={() => void rollbackAssist()}
                >
                  {assistBusy === "rollback" ? "回滚中…" : "撤销本次修复"}
                </button>
              </div>
            )}
            {assistProposal.status === "rolled_back" && (
              <div className="assist-applied-box">
                <span>本次修复已撤销，正文已恢复到修改前版本。</span>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function TaskCard({ task, compact = false }: { task: WorkflowTask; compact?: boolean }) {
  const running = task.status === "running";
  const title = task.task_type === "write_section" ? `第 ${task.section_seq} 章` : `第 ${task.section_seq} 章修复`;
  return (
    <div className={`wf-task ${compact ? "compact " : ""}st-${task.status}`}>
      <div className="wf-task-head">
        <strong>{title}</strong>
        <span className={`badge ${statusTone(task.status)}`}>
          {running && <span className="wf-pulse small" aria-hidden="true" />}
          {TASK_STATUS[task.status] ?? task.status}
        </span>
      </div>
      <p className="wf-task-summary">{task.summary || (task.status === "pending" ? "等待主控调度" : "—")}</p>
      {task.error && <p className="wf-task-error">{task.error}</p>}
      <div className="wf-task-foot">
        {task.task_type === "fix" && <span>第 {task.iteration} 轮</span>}
        {task.elapsed_ms > 0 && <span>{(task.elapsed_ms / 1000).toFixed(1)}s</span>}
        {task.finished_at && <span>{fmtClock(task.finished_at)}</span>}
      </div>
    </div>
  );
}