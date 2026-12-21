import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type DecisionSheet, type WorkflowOverview } from "../api";
import SourcePageLink from "../components/SourcePageLink";
import TenderHeader from "../components/TenderHeader";
import { useTender } from "../useTender";

const RISK_TEXT: Record<string, string> = { high: "高风险", medium: "提醒", low: "关注" };
const WORKFLOW_STATUS: Record<string, string> = {
  queued: "排队中",
  running: "运行中",
  awaiting_user: "等待你处理",
  awaiting_export: "已完成，待导出",
  failed: "异常中断",
  cancelled: "已取消",
};
const WORKFLOW_PHASE: Record<string, string> = {
  preparing: "准备台账与大纲",
  planning: "规划写作",
  writing: "章节写作",
  checking: "规则检查",
  reviewing: "独立审查",
  fixing: "自动修复",
  rechecking: "复核与验证",
  finalizing: "定稿检查",
};
const SOURCE_TEXT: Record<string, string> = {
  check: "24 条规则",
  review: "AI 审查",
  clarify: "澄清与更正",
  selfcheck: "读标自检",
  anonymity: "暗标自检",
  matrix: "评分矩阵",
};

export default function Decision() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { tender, reload: reloadTender } = useTender(id);
  const [sheet, setSheet] = useState<DecisionSheet | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [wf, setWf] = useState<WorkflowOverview | null>(null);
  const [wfBusy, setWfBusy] = useState<string | null>(null);
  const [wfError, setWfError] = useState<string | null>(null);
  const [deadlineOpen, setDeadlineOpen] = useState(false);
  const [deadlineText, setDeadlineText] = useState("");
  const [deadlinePage, setDeadlinePage] = useState("");
  const [deadlineBusy, setDeadlineBusy] = useState(false);
  const [deadlineError, setDeadlineError] = useState<string | null>(null);

  async function load() {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      setSheet(await api.decisionSheet(id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  const loadWf = useCallback(async () => {
    if (!id) return;
    try {
      setWf(await api.workflowOverview(id));
    } catch {
      // 总览里的流程卡片失败不打断主页面
    }
  }, [id]);

  useEffect(() => {
    void load();
    void loadWf();
  }, [id, loadWf]);

  const activeStatus = wf?.active?.status;
  useEffect(() => {
    if (!activeStatus || !["queued", "running"].includes(activeStatus)) return;
    const timer = window.setInterval(() => void loadWf(), 2500);
    return () => window.clearInterval(timer);
  }, [activeStatus, loadWf]);

  async function startWorkflow(mode: "full" | "improve") {
    if (!id || wfBusy) return;
    setWfError(null);
    if (mode === "full") {
      if (tender && tender.counts.sections > 0) {
        const ok = window.confirm(
          `当前已有 ${tender.counts.sections} 章草稿。全 AI 自动写标会重写模型写作章节（旧版本保留快照，可在流程页回滚）。\n\n确认开始？`,
        );
        if (!ok) return;
      }
    } else if (mode === "improve" && (!tender || tender.counts.sections === 0)) {
      setWfError("当前项目还没有正文，先用全 AI 自动写标或 AI 辅助写标生成草稿");
      return;
    }
    setWfBusy(mode);
    try {
      await api.startWorkflow(id, mode, true);
      void reloadTender();
      navigate(`/tenders/${id}/workflow`);
    } catch (e) {
      setWfError((e as Error).message);
      void loadWf();
    } finally {
      setWfBusy(null);
    }
  }

  const fact = (key: string) => sheet?.facts.find((f) => f.key === key);
  const projectName = fact("project_name")?.value || tender?.filename || "—";
  const projectCode = fact("project_code")?.value;
  const tenderer = fact("tenderer")?.value;
  const cd = sheet?.countdown;
  const ms = sheet?.score_matrix.stats;

  function openDeadlineEdit() {
    const row = fact("deadline");
    const parsed = cd?.parsed ? cd.deadline : "";
    setDeadlineText(parsed || row?.value || "");
    setDeadlinePage(row?.page ? String(row.page) : "");
    setDeadlineError(null);
    setDeadlineOpen(true);
  }

  async function saveDeadline(e: React.FormEvent) {
    e.preventDefault();
    if (!id) return;
    const value = deadlineText.trim();
    if (!value) {
      setDeadlineError("请填写投标截止时间，例如 2023-11-14 13:30:00");
      return;
    }
    let page: number | null = null;
    if (deadlinePage.trim()) {
      const n = Number(deadlinePage.trim());
      if (!Number.isInteger(n) || n < 1) {
        setDeadlineError("原文页码需为正整数，或留空");
        return;
      }
      page = n;
    }
    setDeadlineBusy(true);
    setDeadlineError(null);
    try {
      await api.saveFact(id, "deadline", { value, page, source_quote: "" });
      setDeadlineOpen(false);
      await load();
      void reloadTender();
    } catch (err) {
      setDeadlineError((err as Error).message);
    } finally {
      setDeadlineBusy(false);
    }
  }

  return (
    <div className="page decision-page">
      <TenderHeader tender={tender} active="overview" />

      <div className="decision-actions no-print">
        <div>
          <strong>项目总览</strong>
          <span className="muted small">
            {sheet ? `实时汇总于 ${sheet.generated_at}` : "实时汇总"}
          </span>
        </div>
        <div className="export-actions">
          <button className="ghost small" disabled={loading} onClick={() => void load()}>
            {loading ? "刷新中…" : "刷新数据"}
          </button>
          <button className="primary" disabled={!sheet} onClick={() => window.print()}>
            打印 / 另存为 PDF
          </button>
        </div>
      </div>

      <section className="panel workflow-entry no-print">
        <div className="workflow-entry-main">
          <div className="workflow-entry-copy">
            <p className="eyebrow">AI 自动处理</p>
            {wf?.active ? (
              <>
                <h2>
                  {wf.active.mode === "improve" ? "AI 正在处理剩余问题" : "全 AI 自动写标进行中"}
                  <span className={`badge ${wf.active.status === "awaiting_user" ? "warn" : wf.active.status === "running" ? "info" : "muted"}`}>
                    {WORKFLOW_STATUS[wf.active.status] ?? wf.active.status}
                  </span>
                </h2>
                <p className="muted small">
                  {WORKFLOW_PHASE[wf.active.phase] ?? wf.active.phase}
                  {wf.active.summary ? ` · ${wf.active.summary}` : ""}
                </p>
                <div className="workflow-entry-stats">
                  <span className="chip">可自动修复 {wf.active.finding_counts.open}</span>
                  <span className="chip warn">待人工 {wf.active.finding_counts.needs_user}</span>
                  <span className="chip ok">已验证 {wf.active.finding_counts.verified}</span>
                  <span className="chip muted">第 {wf.active.iteration}/{wf.active.max_iterations} 轮</span>
                </div>
              </>
            ) : wf?.latest ? (
              <>
                <h2>
                  {wf.latest.mode === "improve" ? "上一次：自动修复全部可修项" : "上一次：全 AI 自动写标"}
                  <span className={`badge ${wf.latest.status === "awaiting_export" ? "ok" : wf.latest.status === "cancelled" || wf.latest.status === "failed" ? "bad" : "muted"}`}>
                    {WORKFLOW_STATUS[wf.latest.status] ?? wf.latest.status}
                  </span>
                </h2>
                <p className="muted small">{wf.latest.summary || "可以再次运行 AI 自动处理，修复当前稿件里剩余的规则问题与审查建议"}</p>
              </>
            ) : (
              <>
                <h2>还没有运行过 AI 自动流程</h2>
                <p className="muted small">让主控按「写作 → 检查 → 独立审查 → 自动修复 → 复核」跑完整个闭环。</p>
              </>
            )}
          </div>
          <div className="workflow-entry-actions">
            {wf?.active ? (
              <Link className="button primary" to={`/tenders/${id}/workflow`}>
                查看 AI 自动处理 →
              </Link>
            ) : (
              <>
                <button
                  className="button primary"
                  disabled={Boolean(wfBusy)}
                  onClick={() => void startWorkflow("full")}
                >
                  {wfBusy === "full" ? "正在启动…" : "全 AI 自动写标"}
                </button>
                <button
                  className="button ghost"
                  disabled={Boolean(wfBusy) || !tender || tender.counts.sections === 0}
                  title={tender && tender.counts.sections === 0 ? "还没有正文，先生成草稿" : "保留现有正文，只处理剩余问题"}
                  onClick={() => void startWorkflow("improve")}
                >
                  {wfBusy === "improve" ? "正在启动…" : "自动修复全部可修项"}
                </button>
                {wf?.latest && (
                  <Link className="small" to={`/tenders/${id}/workflow`}>
                    查看上次流程 →
                  </Link>
                )}
              </>
            )}
          </div>
        </div>
        {wfError && <div className="alert bad">{wfError}</div>}
      </section>

      {error && <div className="alert bad">{error}</div>}
      {loading && !sheet ? (
        <p className="empty">正在汇总项目总览，请稍候…</p>
      ) : sheet ? (
        <>
          <section className="decision-hero panel">
            <div className="dh-main">
              <p className="eyebrow">PROJECT OVERVIEW</p>
              <h1>{projectName}</h1>
              <div className="dh-meta">
                {projectCode && <span>项目编号：{projectCode}</span>}
                {tenderer && <span>招标人：{tenderer}</span>}
                <span>原件：{sheet.tender.filename}（{sheet.tender.page_count} 页）</span>
              </div>
              <div className={`verdict ${sheet.export.can_export ? "ok" : "bad"}`}>
                <span className={`badge ${sheet.export.can_export ? "ok" : "bad"}`}>
                  {sheet.export.can_export ? "允许导出" : "暂不可提交"}
                </span>
                <p>{sheet.verdict}</p>
              </div>
            </div>
            <div className={`countdown-box ${cd?.expired ? "expired" : cd?.urgent ? "urgent" : ""}`}>
              <small>距投标截止</small>
              {cd?.parsed ? (
                cd.expired ? (
                  <strong>已截止</strong>
                ) : (
                  <strong>
                    {cd.days} <em>天</em> {cd.hours} <em>小时</em>
                  </strong>
                )
              ) : (
                <strong className="countdown-raw">{cd?.deadline || "未提取"}</strong>
              )}
              <span>{cd?.deadline}</span>
              {cd?.note && <em className="countdown-note">{cd.note}</em>}
              <div className="countdown-actions no-print-inline">
                {fact("deadline")?.page ? (
                  <SourcePageLink
                    tenderId={sheet.tender.id}
                    page={fact("deadline")?.page}
                    quote={fact("deadline")?.source_quote || cd?.deadline}
                    label="原文"
                  />
                ) : null}
                <button type="button" className="countdown-edit-btn" onClick={openDeadlineEdit}>
                  {fact("deadline") ? "修改截止时间" : "补充截止时间"}
                </button>
              </div>
            </div>
          </section>

          <section className="decision-kpis">
            <div className="dk ok">
              <small>规则通过</small>
              <strong>{sheet.three_state.pass}</strong>
              <em>共 {sheet.three_state.total} 条</em>
            </div>
            <div className={`dk ${sheet.three_state.must_fix ? "bad" : "ok"}`}>
              <small>必须修</small>
              <strong>{sheet.three_state.must_fix}</strong>
              <em>阻断 {sheet.export.blockers} 条</em>
            </div>
            <div className={`dk ${sheet.three_state.unverifiable ? "warn" : "ok"}`}>
              <small>无法核验</small>
              <strong>{sheet.three_state.unverifiable}</strong>
              <em>需人工确认</em>
            </div>
            <div className={`dk ${sheet.redlines.total ? "bad" : "ok"}`}>
              <small>废标红线</small>
              <strong>{sheet.redlines.total}</strong>
              <em>开标 {sheet.redlines.opening} · 评审 {sheet.redlines.evaluation}</em>
            </div>
            <div className="dk">
              <small>评分覆盖</small>
              <strong>{Math.round(sheet.score_matrix.resolved_rate * 100)}%</strong>
              <em>已响应 {ms?.responded_value ?? 0} / {ms?.score_total ?? 0} 分</em>
            </div>
            <div className={`dk ${(sheet.anonymity.stats.high ?? 0) ? "bad" : "ok"}`}>
              <small>暗标高风险</small>
              <strong>{sheet.anonymity.stats.high ?? 0}</strong>
              <em>提醒 {sheet.anonymity.stats.medium ?? 0} · 重复 {sheet.anonymity.duplicate_groups}</em>
            </div>
          </section>

          <section className="panel decision-section">
            <header className="decision-head">
              <div>
                <h2>风险条</h2>
                <span className="muted small">
                  高风险 {sheet.risk_counts.high} · 提醒 {sheet.risk_counts.medium} · 关注 {sheet.risk_counts.low}
                </span>
              </div>
              <Link className="small no-print" to={`/tenders/${sheet.tender.id}/check`}>
                去检查页处理 →
              </Link>
            </header>
            {sheet.risks.length === 0 ? (
              <p className="empty">当前没有风险项。</p>
            ) : (
              <ol className="risk-list">
                {sheet.risks.map((r, i) => (
                  <li key={`${r.source}-${r.title}-${i}`} className={`risk-row ${r.level}`}>
                    <span className={`badge ${r.level === "high" ? "bad" : r.level === "medium" ? "warn" : "muted"}`}>
                      {RISK_TEXT[r.level] ?? r.level}
                    </span>
                    <div className="risk-body">
                      <div className="risk-title">
                        <strong>{r.title}</strong>
                        <span className="tag">{SOURCE_TEXT[r.source] ?? r.source} · {r.kind}</span>
                      </div>
                      <p>{r.detail}</p>
                      {r.hint && <small className="muted">{r.hint}</small>}
                    </div>
                    <div className="risk-side">
                      {r.page ? <SourcePageLink tenderId={sheet.tender.id} page={r.page} quote={r.detail} /> : null}
                      {r.source === "check" && (
                        <Link className="small no-print" to={`/tenders/${sheet.tender.id}/check`}>
                          去处理
                        </Link>
                      )}
                      {(r.source === "review" || r.source === "matrix") && r.section_id && (
                        <Link
                          className="small no-print"
                          to={`/tenders/${sheet.tender.id}/outline?section=${r.section_id}`}
                        >
                          去这一章
                        </Link>
                      )}
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>

          <div className="decision-masonry">
            <section className="panel decision-section overview-ai">
              <header className="decision-head">
                <div>
                  <h2>AI 参与</h2>
                  <span className="muted small">哪些环节用了模型，哪些是规则/模板</span>
                </div>
                <Link className="small no-print" to={`/tenders/${sheet.tender.id}/check?filter=ai`}>
                  查看 AI 审查 →
                </Link>
              </header>
              <div className="ai-summary-grid">
                <div>
                  <small>读标台账</small>
                  <strong>{sheet.facts.length} 条</strong>
                  <em>抽取字段保留页码与原文</em>
                </div>
                <div>
                  <small>模型写作</small>
                  <strong>{sheet.ai.model_sections} 章</strong>
                  <em>
                    共 {sheet.ai.sections_total} 章正文
                    {sheet.ai.heading_sections > 0 ? ` · ${sheet.ai.heading_sections} 个分组标题` : ""}
                    {sheet.ai.citations > 0
                      ? ` · 引用素材 ${sheet.ai.citations} 处（${sheet.ai.cited_sections} 章）`
                      : " · 暂无素材引用"}
                  </em>
                </div>
                <div>
                  <small>独立审查</small>
                  <strong>
                    {!sheet.ai.review.present
                      ? "未运行"
                      : sheet.ai.review.stale
                        ? "已过期"
                        : `${sheet.ai.review.total} 条`}
                  </strong>
                  <em>
                    {!sheet.ai.review.present
                      ? "到检查页的问题清单里手动触发"
                      : sheet.ai.review.stale
                        ? "正文已修改，建议重新审查"
                        : `高 ${sheet.ai.review.high} · 中 ${sheet.ai.review.medium} · 低 ${sheet.ai.review.low}`}
                  </em>
                </div>
                <div>
                  <small>规则 / 模板章节</small>
                  <strong>
                    {sheet.ai.template_sections + sheet.ai.quoted_sections + sheet.ai.placeholder_sections} 章
                  </strong>
                  <em>
                    照录 {sheet.ai.quoted_sections} · 模板 {sheet.ai.template_sections} · 占位 {sheet.ai.placeholder_sections}，不调用模型
                  </em>
                </div>
              </div>
              <p className="muted small decision-footnote">
                24 条规则、待填项扫描与回填、盖章匹配和 docx 导出均由规则与代码完成。
              </p>
            </section>

            <section className="panel decision-section overview-clarify">
              <header className="decision-head">
                <div>
                  <h2>澄清与更正</h2>
                  <span className="muted small">澄清 / 更正 / 答疑附件与主文件逐字段对账</span>
                </div>
                <Link className="small no-print" to={`/tenders/${sheet.tender.id}/facts?tab=documents`}>
                  管理附件与对账 →
                </Link>
              </header>
              {sheet.clarifications.error ? (
                <p className="empty">对账暂不可用：{sheet.clarifications.error}</p>
              ) : (
                <>
                  <div className="clarify-summary">
                    <div>
                      <small>已登记附件</small>
                      <strong>{sheet.clarifications.attachments}</strong>
                    </div>
                    <div className={sheet.clarifications.conflicts > 0 ? "bad" : ""}>
                      <small>冲突</small>
                      <strong>{sheet.clarifications.conflicts}</strong>
                    </div>
                    <div>
                      <small>一致</small>
                      <strong>{sheet.clarifications.consistent}</strong>
                    </div>
                    <div>
                      <small>无法核验</small>
                      <strong>{sheet.clarifications.unverifiable}</strong>
                    </div>
                  </div>
                  {sheet.clarifications.items.length > 0 ? (
                    <ul className="mini-list">
                      {sheet.clarifications.items.slice(0, 3).map((it, idx) => (
                        <li key={`${it.label}-${idx}`}>
                          <span className="badge bad">冲突</span>
                          <span className="mini-main">
                            <strong>{it.label}</strong>
                            <small className="muted">
                              主文件：{it.main_value || "未抽取"} · {it.document_name || "附件"}：{it.doc_value || "—"}
                            </small>
                          </span>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <p className="empty">
                      {sheet.clarifications.attachments > 0
                        ? "已上传附件，未发现字段冲突。"
                        : "还没有澄清 / 更正 / 答疑附件。"}
                    </p>
                  )}
                </>
              )}
            </section>

            <section className="panel decision-section">
              <header className="decision-head">
                <div>
                  <h2>评分总分与响应</h2>
                </div>
                <Link className="small no-print" to={`/tenders/${sheet.tender.id}/facts?tab=matrix`}>
                  查看响应矩阵 →
                </Link>
              </header>
              <div className="score-brief">
                <div>
                  <small>评分项合计</small>
                  <strong>{ms?.score_total ?? 0} 分</strong>
                  <em>
                    {ms?.missing_score ? `${ms.missing_score} 项缺分值` : "分值已全部抽到"}
                    {ms?.hundred_scale_ok === false ? " · 非百分制，请核对" : ""}
                  </em>
                </div>
                <div>
                  <small>必须修 / 无法核验</small>
                  <strong>
                    {ms?.must_fix ?? 0} <span className="muted">/</span> {ms?.unverifiable ?? 0}
                  </strong>
                  <em>覆盖偏低 {ms?.partial ?? 0} 项 · 不需应答 {ms?.not_required ?? 0} 项</em>
                </div>
              </div>
              <div className="cov-track big">
                <span style={{ width: `${Math.round((ms?.value_coverage ?? 0) * 100)}%` }} />
              </div>
              <p className="muted small">按分值覆盖 {Math.round((ms?.value_coverage ?? 0) * 100)}% · 按项覆盖 {Math.round((ms?.coverage_rate ?? 0) * 100)}%</p>
              {sheet.score_matrix.unresolved.length > 0 ? (
                <ul className="mini-list">
                  {sheet.score_matrix.unresolved.slice(0, 6).map((it) => (
                    <li key={it.seq}>
                      <span className={`badge ${it.status === "must_fix" ? "bad" : "warn"}`}>{it.status_label}</span>
                      <span className="mini-main">
                        <strong>{it.factor}</strong>
                        <small className="muted">{it.reason}</small>
                      </span>
                      <span className="muted small">{it.max_score ?? "—"} 分</span>
                      <SourcePageLink tenderId={sheet.tender.id} page={it.page} quote={it.factor} />
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="empty">所有评分项都有对应章节。</p>
              )}
            </section>

            <section className="panel decision-section">
              <header className="decision-head">
                <div>
                  <h2>废标红线</h2>
                  <span className="muted small">开标判无效 {sheet.redlines.opening} 条 · 评审否决 {sheet.redlines.evaluation} 条</span>
                </div>
                <Link className="small no-print" to={`/tenders/${sheet.tender.id}/facts?tab=rejects`}>
                  全部否决条款 →
                </Link>
              </header>
              {sheet.redlines.items.length === 0 ? (
                <p className="empty">台账里没有抽取到否决条款。</p>
              ) : (
                <ul className="mini-list redline-list">
                  {sheet.redlines.items.map((r) => (
                    <li key={r.id}>
                      <span className={`badge ${r.stage === "opening" ? "bad" : "warn"}`}>{r.stage_label}</span>
                      <span className="mini-main">
                        <strong>{r.clause}</strong>
                        {r.source_quote && <small className="muted">{r.source_quote}</small>}
                      </span>
                      <SourcePageLink tenderId={sheet.tender.id} page={r.page} quote={r.source_quote} />
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="panel decision-section">
              <header className="decision-head">
                <div>
                  <h2>关键台账</h2>
                  <span className="muted small">点击页码查看原文摘录并跳 PDF</span>
                </div>
                <Link className="small no-print" to={`/tenders/${sheet.tender.id}/facts`}>
                  全部台账 →
                </Link>
              </header>
              {sheet.facts.length === 0 ? (
                <p className="empty">还没有抽取到台账事实。</p>
              ) : (
                <dl className="fact-grid">
                  {sheet.facts.map((f) => (
                    <div key={f.key}>
                      <dt>{f.label}</dt>
                      <dd>{f.value || "—"}</dd>
                      {f.page ? (
                        <SourcePageLink tenderId={sheet.tender.id} page={f.page} quote={f.source_quote || f.value} />
                      ) : null}
                    </div>
                  ))}
                </dl>
              )}
            </section>

            <section className="panel decision-section">
              <header className="decision-head">
                <div>
                  <h2>暗标与重复自检</h2>
                </div>
                <Link className="small no-print" to={`/tenders/${sheet.tender.id}/check`}>
                  查看完整扫描 →
                </Link>
              </header>
              {sheet.anonymity.error ? (
                <p className="empty">暗标扫描未完成：{sheet.anonymity.error}</p>
              ) : sheet.anonymity.items.length === 0 ? (
                <p className="empty">未发现暗标高 / 中风险项。</p>
              ) : (
                <ul className="mini-list">
                  {sheet.anonymity.items.map((it) => (
                    <li key={it.key}>
                      <span className={`badge ${it.risk === "high" ? "bad" : "warn"}`}>
                        {it.risk === "high" ? "高风险" : "提醒"}
                      </span>
                      <span className="mini-main">
                        <strong>{it.label}</strong>
                        <small className="muted">{it.message}</small>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              <p className="muted small decision-footnote">
                读标自检：排查 {sheet.selfcheck.checked_pages} 页，发现 {sheet.selfcheck.findings} 处前后矛盾。
              </p>
            </section>
          </div>
        </>
      ) : null}

      {deadlineOpen && (
        <div
          className="fact-edit-backdrop no-print"
          onMouseDown={() => !deadlineBusy && setDeadlineOpen(false)}
        >
          <form
            className="fact-edit-modal"
            role="dialog"
            aria-modal="true"
            aria-label="修改投标截止时间"
            onSubmit={(e) => void saveDeadline(e)}
            onMouseDown={(e) => e.stopPropagation()}
          >
            <header className="fact-edit-head">
              <div>
                <p className="eyebrow">项目台账 · 人工修正</p>
                <h3>修改 / 补充投标截止时间</h3>
              </div>
              <button
                type="button"
                className="ghost small"
                disabled={deadlineBusy}
                onClick={() => setDeadlineOpen(false)}
              >
                关闭
              </button>
            </header>
            <div className="fact-edit-body">
              <label className="fact-edit-field">
                <span>投标截止时间</span>
                <input
                  autoFocus
                  value={deadlineText}
                  onChange={(e) => setDeadlineText(e.target.value)}
                  placeholder="例如：2023-11-14 13:30:00"
                  disabled={deadlineBusy}
                />
                <small className="muted">支持 2023-11-14 13:30:00、2026年12月25日 09:30 等格式。</small>
              </label>
              <label className="fact-edit-field">
                <span>原文页码（可选）</span>
                <input
                  type="number"
                  min={1}
                  max={tender?.counts.pages || undefined}
                  value={deadlinePage}
                  onChange={(e) => setDeadlinePage(e.target.value)}
                  placeholder="例如：20"
                  disabled={deadlineBusy}
                />
              </label>
              <p className="muted small fact-edit-hint">
                保存后立即更新项目总览倒计时，并作为后续检查与写作的台账依据；原来源摘录会被清空，避免继续引用错误句子。
              </p>
              {deadlineError && <div className="alert bad">{deadlineError}</div>}
            </div>
            <footer className="fact-edit-foot">
              <button type="button" className="ghost" disabled={deadlineBusy} onClick={() => setDeadlineOpen(false)}>
                取消
              </button>
              <button type="submit" className="primary" disabled={deadlineBusy}>
                {deadlineBusy ? "保存中…" : "保存修改"}
              </button>
            </footer>
          </form>
        </div>
      )}
    </div>
  );
}