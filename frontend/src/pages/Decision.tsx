import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type DecisionSheet } from "../api";
import SourcePageLink from "../components/SourcePageLink";
import TenderHeader from "../components/TenderHeader";
import { useTender } from "../useTender";

const RISK_TEXT: Record<string, string> = { high: "高风险", medium: "提醒", low: "关注" };
const SOURCE_TEXT: Record<string, string> = {
  check: "24 条规则",
  selfcheck: "读标自检",
  anonymity: "暗标自检",
  matrix: "评分矩阵",
};

export default function Decision() {
  const { id } = useParams();
  const { tender } = useTender(id);
  const [sheet, setSheet] = useState<DecisionSheet | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  useEffect(() => {
    void load();
  }, [id]);

  const fact = (key: string) => sheet?.facts.find((f) => f.key === key);
  const projectName = fact("project_name")?.value || tender?.filename || "—";
  const projectCode = fact("project_code")?.value;
  const tenderer = fact("tenderer")?.value;
  const cd = sheet?.countdown;
  const ms = sheet?.score_matrix.stats;

  return (
    <div className="page decision-page">
      <TenderHeader tender={tender} active="decision" />

      <div className="decision-actions no-print">
        <div>
          <strong>一页纸决策单</strong>
          <span className="muted small">
            {sheet ? ` · 实时汇总于 ${sheet.generated_at}` : ""} · 数据来自台账、规则、自检、评分矩阵与暗标扫描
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

      {error && <div className="alert bad">{error}</div>}
      {loading && !sheet ? (
        <p className="empty">正在汇总决策单（含暗标自检），稍等喵…</p>
      ) : sheet ? (
        <>
          <section className="decision-hero panel">
            <div className="dh-main">
              <p className="eyebrow">BID DECISION BRIEF</p>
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
              {fact("deadline")?.page ? (
                <span className="no-print-inline">
                  <SourcePageLink
                    tenderId={sheet.tender.id}
                    page={fact("deadline")?.page}
                    quote={fact("deadline")?.source_quote || cd?.deadline}
                    label="原文"
                  />
                </span>
              ) : null}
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
              <p className="empty">当前没有需要列出的风险项，保持人工复核。</p>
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
                      <SourcePageLink tenderId={sheet.tender.id} page={r.page} quote={r.detail} />
                      {r.source === "check" && (
                        <Link className="small no-print" to={`/tenders/${sheet.tender.id}/check`}>
                          去处理
                        </Link>
                      )}
                      {r.source === "matrix" && r.section_id && (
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

          <div className="decision-grid">
            <section className="panel decision-section">
              <header className="decision-head">
                <div>
                  <h2>评分总分与响应</h2>
                  <span className="muted small">口径同 R03 / R10–R12；关键词覆盖仅作提示</span>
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
          </div>

          <div className="decision-grid">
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
                  <span className="muted small">独立检查包，不占 24 条规则编号；只本地解析</span>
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
                读标自检：排查 {sheet.selfcheck.checked_pages} 页，发现 {sheet.selfcheck.findings} 处前后矛盾；检查结果只辅助自查，不替代人工复核。
              </p>
            </section>
          </div>
        </>
      ) : null}
    </div>
  );
}