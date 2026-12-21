import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  api,
  type Block,
  type ExportRecord,
  type Fact,
  type IssueReport,
  type Reject,
  type ReviewReport,
  type Score,
  type Section,
  type Tender,
} from "../api";
import { STATE_TEXT, STATUS_TEXT, STATUS_TONE, STRATEGY_TEXT, fmtTime } from "../format";
import { RichFillText } from "../fillImages";

type ViewerTab = "content" | "check" | "ledger" | "exports";
type IssueFilter = "all" | "must_fix" | "unverifiable" | "pass";

const SCORE_KIND: Record<string, string> = { score: "评分", veto: "否决", rule: "规则" };
const FACT_STATE: Record<string, string> = { ok: "已核验", unverifiable: "无法核验", missing: "未找到" };
const SEVERITY: Record<string, string> = { high: "高", medium: "中", low: "低" };
const SEVERITY_TONE: Record<string, string> = { high: "bad", medium: "warn", low: "muted" };

function renderBlocks(blocks: Block[] | undefined, fallback: string, tenderId: string) {
  if (!blocks || blocks.length === 0) {
    return fallback ? (
      <p className="viewer-para">
        <RichFillText text={fallback} tenderId={tenderId} />
      </p>
    ) : (
      <p className="empty">这一章还没有正文。</p>
    );
  }
  return blocks.map((block, index) => {
    if (block.type === "text") {
      return (
        <p className="viewer-para" key={`text-${index}`}>
          <RichFillText text={block.text} tenderId={tenderId} />
        </p>
      );
    }
    return (
      <div className="viewer-table-wrap" key={`table-${index}`}>
        <table className="table viewer-table">
          <tbody>
            {block.rows.map((row, r) => (
              <tr key={r}>
                {row.map((cell, c) => (
                  <td key={c}>
                    <RichFillText text={cell} tenderId={tenderId} />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  });
}

/** 只读访客的项目查看页：可阅读标书正文、检查结果、AI 审查与读标要点，并下载已有成品。 */
export default function ViewerTender() {
  const { id } = useParams();
  const [tender, setTender] = useState<Tender | null>(null);
  const [history, setHistory] = useState<ExportRecord[]>([]);
  const [sections, setSections] = useState<Section[]>([]);
  const [activeSectionId, setActiveSectionId] = useState<number | null>(null);
  const [issues, setIssues] = useState<IssueReport | null>(null);
  const [review, setReview] = useState<ReviewReport | null>(null);
  const [facts, setFacts] = useState<Fact[]>([]);
  const [scores, setScores] = useState<Score[]>([]);
  const [rejects, setRejects] = useState<Reject[]>([]);
  const [tab, setTab] = useState<ViewerTab>("content");
  const [issueFilter, setIssueFilter] = useState<IssueFilter>("all");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!id) return;
    let alive = true;
    setLoading(true);
    setError(null);
    setTab("content");
    setActiveSectionId(null);
    api
      .get(id)
      .then((t) => alive && setTender(t))
      .catch((e) => alive && setError((e as Error).message))
      .finally(() => alive && setLoading(false));
    api
      .exportHistory(id)
      .then((res) => alive && setHistory(res.items || []))
      .catch(() => undefined);
    api
      .sections(id)
      .then((list) => {
        if (!alive) return;
        setSections(list);
        setActiveSectionId(list[0]?.id ?? null);
      })
      .catch(() => undefined);
    api
      .issues(id)
      .then((report) => alive && setIssues(report))
      .catch(() => undefined);
    api
      .review(id)
      .then((report) => alive && setReview(report))
      .catch(() => undefined);
    api
      .facts(id)
      .then((list) => alive && setFacts(list))
      .catch(() => undefined);
    api
      .scores(id)
      .then((list) => alive && setScores(list))
      .catch(() => undefined);
    api
      .rejects(id)
      .then((list) => alive && setRejects(list))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [id]);

  const exports: ExportRecord[] = [];
  if (tender?.last_export?.file) exports.push(tender.last_export);
  for (const item of history) {
    if (item.file && !exports.some((e) => e.file === item.file)) exports.push(item);
  }

  const activeSection = sections.find((s) => s.id === activeSectionId) ?? sections[0] ?? null;
  const issueStats = issues?.stats;
  const issueItems = (issues?.items ?? []).filter((i) => (issueFilter === "all" ? true : i.state === issueFilter));
  const reviewFindings = review?.findings ?? [];
  const tabs: Array<{ key: ViewerTab; label: string; count?: number }> = [
    { key: "content", label: "标书正文", count: sections.length },
    { key: "check", label: "检查结果", count: issueStats?.total ?? 0 },
    { key: "ledger", label: "读标要点", count: facts.length + scores.length + rejects.length },
    { key: "exports", label: "成品下载", count: exports.length },
  ];

  return (
    <div className="page viewer-tender-page">
      <div className="viewer-tender-top">
        <Link to="/generate" className="back">
          ← 返回标书生成
        </Link>
        <div className="viewer-tender-top-right">
          <Link to="/generate?tab=bidcheck" className="button ghost small">
            标书体检
          </Link>
          <span className="readonly-chip">只读访客 · 仅查看与下载</span>
        </div>
      </div>

      {error && <div className="alert bad">{error}</div>}
      {loading && !tender ? (
        <p className="empty">正在加载项目信息…</p>
      ) : tender ? (
        <>
          <section className="panel viewer-tender-card">
            <p className="eyebrow">项目概览</p>
            <h1>{tender.filename}</h1>
            <div className="viewer-tender-badges">
              <span className={`badge ${STATUS_TONE[tender.status] ?? "muted"}`}>
                {STATUS_TEXT[tender.status] ?? tender.status}
              </span>
              {tender.bid_mode === "dark" && <span className="badge warn">暗标</span>}
              {tender.owner_name && <span className="badge muted">归属：{tender.owner_name}</span>}
              {tender.bidder_profile_name && <span className="badge muted">资料：{tender.bidder_profile_name}</span>}
            </div>
            <div className="viewer-tender-stats">
              <div>
                <small>招标页数</small>
                <strong>{tender.counts.pages || "—"}</strong>
              </div>
              <div>
                <small>已生成章节</small>
                <strong>{tender.counts.sections || "—"}</strong>
              </div>
              <div>
                <small>正文字数</small>
                <strong>{tender.counts.words.toLocaleString()}</strong>
              </div>
              <div>
                <small>检查问题</small>
                <strong>{tender.counts.issues || 0}</strong>
              </div>
              <div>
                <small>创建时间</small>
                <strong className="small-strong">{fmtTime(tender.created_at)}</strong>
              </div>
            </div>
            <p className="muted small">
              只读访客可阅读标书正文、检查结果、AI 审查与读标要点，并下载已有成品；不能修改内容、运行 AI 流程、上传或删除项目。
            </p>
          </section>

          <div className="viewer-tabs" role="tablist" aria-label="只读项目内容">
            {tabs.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={tab === t.key}
                className={`viewer-tab${tab === t.key ? " active" : ""}`}
                onClick={() => setTab(t.key)}
              >
                <span>{t.label}</span>
                {typeof t.count === "number" && <em>{t.count}</em>}
              </button>
            ))}
          </div>

          {tab === "content" && (
            <section className="panel viewer-reader-panel">
              {sections.length === 0 ? (
                <p className="empty">这个项目还没有生成章节正文。</p>
              ) : (
                <div className="viewer-reader">
                  <aside className="viewer-section-list" aria-label="章节列表">
                    <header>
                      <strong>章节</strong>
                      <small className="muted">{sections.length} 章</small>
                    </header>
                    <div className="viewer-section-items">
                      {sections.map((s) => (
                        <button
                          key={s.id}
                          type="button"
                          className={`viewer-section-item${activeSection?.id === s.id ? " active" : ""}`}
                          onClick={() => setActiveSectionId(s.id)}
                        >
                          <span className="seq">{s.seq}</span>
                          <span className="title">{s.title}</span>
                          <small>{s.word_count} 字</small>
                        </button>
                      ))}
                    </div>
                  </aside>
                  {activeSection ? (
                    <article className="viewer-section-article">
                      <header>
                        <p className="eyebrow">第 {activeSection.seq} 章</p>
                        <h2>{activeSection.title}</h2>
                        <p className="muted small">
                          {activeSection.word_count} 字 · 版本 v{activeSection.version}
                          {activeSection.strategy ? ` · ${STRATEGY_TEXT[activeSection.strategy] ?? activeSection.strategy}` : ""}
                        </p>
                      </header>
                      <div className="viewer-section-body">
                        {renderBlocks(activeSection.blocks, activeSection.body, id ?? "")}
                      </div>
                    </article>
                  ) : null}
                </div>
              )}
            </section>
          )}

          {tab === "check" && (
            <>
              <section className="panel">
                <header className="panel-head">
                  <div>
                    <h2>合规检查（24 条规则）</h2>
                    <p className="muted small">项目当前检查结论，只读展示；如需修复或重新检查，请由管理员/编辑者操作。</p>
                  </div>
                </header>
                {!issues ? (
                  <p className="empty">还没有检查结果。</p>
                ) : (
                  <>
                    <div className="viewer-check-stats">
                      <div className="ok">
                        <small>通过</small>
                        <strong>{issueStats?.pass_ ?? 0}</strong>
                      </div>
                      <div className="bad">
                        <small>必须修</small>
                        <strong>{issueStats?.must_fix ?? 0}</strong>
                      </div>
                      <div className="warn">
                        <small>无法核验</small>
                        <strong>{issueStats?.unverifiable ?? 0}</strong>
                      </div>
                      <div>
                        <small>导出状态</small>
                        <strong className="small-strong">{issueStats?.can_export ? "可导出" : "存在阻断"}</strong>
                      </div>
                    </div>
                    <div className="segmented viewer-segmented">
                      {(["all", "must_fix", "unverifiable", "pass"] as IssueFilter[]).map((f) => (
                        <button key={f} className={issueFilter === f ? "on" : ""} onClick={() => setIssueFilter(f)}>
                          {f === "all" ? "全部" : STATE_TEXT[f] ?? f}
                          <span>
                            {f === "all"
                              ? issues.items.length
                              : issues.items.filter((i) => i.state === f).length}
                          </span>
                        </button>
                      ))}
                    </div>
                    <table className="table issues">
                      <thead>
                        <tr>
                          <th>规则</th>
                          <th>结论</th>
                          <th>说明</th>
                          <th>怎么改</th>
                        </tr>
                      </thead>
                      <tbody>
                        {issueItems.length === 0 && (
                          <tr>
                            <td colSpan={4} className="empty">
                              这一类没有条目。
                            </td>
                          </tr>
                        )}
                        {issueItems.map((it) => (
                          <tr key={it.id}>
                            <td className="mono">{it.rule_id}</td>
                            <td>
                              <span className={`badge ${it.state === "pass" ? "ok" : it.state === "must_fix" ? "bad" : "warn"}`}>
                                {STATE_TEXT[it.state] ?? it.state}
                              </span>
                            </td>
                            <td>
                              {it.message}
                              {it.page ? <span className="issue-page">第 {it.page} 页</span> : null}
                            </td>
                            <td className="muted">{it.suggestion ?? it.reason ?? "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </>
                )}
              </section>

              <section className="panel">
                <header className="panel-head">
                  <div>
                    <h2>AI 独立审查</h2>
                    <p className="muted small">写作之外的独立审查建议，只读展示，不占 24 条规则编号。</p>
                  </div>
                  {review?.stats?.total ? <span className="badge muted">{review.stats.total} 条</span> : null}
                </header>
                {review?.stale && (
                  <div className="alert warn">审查结果可能已过期：{review.stale_reason || "正文在此之后有修改"}</div>
                )}
                {reviewFindings.length === 0 ? (
                  <p className="empty">暂无 AI 独立审查结果。</p>
                ) : (
                  <ul className="viewer-review-list">
                    {reviewFindings.map((f, idx) => (
                      <li key={f.finding_id || idx} className={`viewer-review-item ${f.severity}`}>
                        <div className="viewer-review-head">
                          <span className={`badge ${SEVERITY_TONE[f.severity] ?? "muted"}`}>
                            {SEVERITY[f.severity] ?? f.severity}风险
                          </span>
                          {f.category && <span className="tag">{f.category}</span>}
                          {f.section_seq ? <span className="muted small">第 {f.section_seq} 章</span> : null}
                          {f.status && <span className="muted small">状态：{f.status}</span>}
                        </div>
                        {f.quote && <blockquote className="viewer-review-quote">{f.quote}</blockquote>}
                        <p className="viewer-review-issue">{f.issue}</p>
                        {f.suggestion && <p className="viewer-review-suggestion">建议：{f.suggestion}</p>}
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </>
          )}

          {tab === "ledger" && (
            <>
              <section className="panel">
                <header className="panel-head">
                  <div>
                    <h2>项目关键信息</h2>
                    <p className="muted small">从招标文件提炼的台账要点，只读展示。</p>
                  </div>
                </header>
                {facts.length === 0 ? (
                  <p className="empty">暂无项目关键信息。</p>
                ) : (
                  <table className="table">
                    <thead>
                      <tr>
                        <th>事项</th>
                        <th>取值</th>
                        <th className="num">页码</th>
                        <th>状态</th>
                      </tr>
                    </thead>
                    <tbody>
                      {facts.map((f, index) => (
                        <tr key={`${f.fact_key}-${index}`}>
                          <td className="mono">{f.fact_key}</td>
                          <td>
                            {f.value}
                            {f.unit ? ` ${f.unit}` : ""}
                            {f.source_quote ? <blockquote className="viewer-quote">{f.source_quote}</blockquote> : null}
                          </td>
                          <td className="num">{f.page ?? "—"}</td>
                          <td>
                            <span className={`badge ${f.state === "ok" ? "ok" : "warn"}`}>
                              {FACT_STATE[f.state] ?? f.state}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>

              <section className="panel">
                <header className="panel-head">
                  <div>
                    <h2>评分与否决条款</h2>
                    <p className="muted small">共 {scores.length} 条评分/规则/否决项，{rejects.length} 条否决条款。</p>
                  </div>
                </header>
                {scores.length === 0 ? (
                  <p className="empty">暂无评分与规则条目。</p>
                ) : (
                  <table className="table">
                    <thead>
                      <tr>
                        <th className="num">序号</th>
                        <th>类型</th>
                        <th>评审因素</th>
                        <th>评审标准</th>
                        <th className="num">分值</th>
                        <th className="num">页码</th>
                      </tr>
                    </thead>
                    <tbody>
                      {scores.map((s, index) => (
                        <tr key={`${s.seq}-${s.kind}-${s.factor}-${index}`}>
                          <td className="num">{s.seq}</td>
                          <td>
                            <span className={`badge ${s.kind === "veto" ? "bad" : s.kind === "rule" ? "muted" : "ok"}`}>
                              {SCORE_KIND[s.kind] ?? s.kind}
                            </span>
                          </td>
                          <td>{s.factor}</td>
                          <td className="muted">{s.standard}</td>
                          <td className="num">{s.max_score ?? "—"}</td>
                          <td className="num">{s.page ?? "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>

              <section className="panel">
                <header className="panel-head">
                  <div>
                    <h2>否决条款</h2>
                    <p className="muted small">导致废标的关键条款，只读展示。</p>
                  </div>
                </header>
                {rejects.length === 0 ? (
                  <p className="empty">暂无否决条款。</p>
                ) : (
                  <table className="table">
                    <thead>
                      <tr>
                        <th>阶段</th>
                        <th>条款</th>
                        <th className="num">页码</th>
                        <th>原文摘录</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rejects.map((r) => (
                        <tr key={r.id}>
                          <td>{r.stage === "opening" ? "开标" : "评审"}</td>
                          <td>{r.clause}</td>
                          <td className="num">{r.page ?? "—"}</td>
                          <td className="muted">{r.source_quote || "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </section>
            </>
          )}

          {tab === "exports" && (
            <section className="panel viewer-tender-downloads">
              <header className="panel-head">
                <div>
                  <h2>已有成品</h2>
                  <p className="muted small">可下载项目已导出的标书文件；如无可下载文件，请联系管理员或编辑者先导出。</p>
                </div>
              </header>
              {exports.length === 0 ? (
                <p className="empty">这个项目还没有导出成品。</p>
              ) : (
                <div className="viewer-download-list">
                  {exports.map((item, idx) => (
                    <div className="viewer-download-row" key={item.file || idx}>
                      <div>
                        <strong>{item.filename || item.file}</strong>
                        <small className="muted">
                          {item.at ? fmtTime(item.at) : "导出时间未知"}
                          {item.size ? ` · ${(item.size / 1024 / 1024).toFixed(2)} MB` : ""}
                        </small>
                      </div>
                      <a
                        className="button primary small"
                        href={api.exportDownloadUrl(tender.id, item.file)}
                        target="_blank"
                        rel="noreferrer"
                      >
                        下载成品
                      </a>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </>
      ) : null}
    </div>
  );
}