import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  api,
  type Fact,
  type BidderChecklist,
  type Reject,
  type Score,
  type ScoreMatrix,
  type SelfCheckReport,
} from "../api";
import { IconAlert, IconBook, IconChart, IconShield } from "../components/Icons";
import SourcePageLink from "../components/SourcePageLink";
import TenderHeader from "../components/TenderHeader";
import { useJob } from "../useJob";
import { useTender } from "../useTender";
import { DocumentsContent } from "./Documents";

type Tab = "facts" | "scores" | "matrix" | "rejects" | "documents";
type ExtractTab = Exclude<Tab, "documents">;
type MatrixFilter = "all" | "must_fix" | "unverifiable" | "partial" | "responded";

const MODULE_OF_TAB: Record<ExtractTab, { module: string; label: string }> = {
  facts: { module: "basic", label: "项目信息" },
  scores: { module: "scoring", label: "评分" },
  matrix: { module: "scoring", label: "评分" },
  rejects: { module: "reject", label: "否决" },
};

function isTab(value: string | null): value is Tab {
  return value === "facts" || value === "scores" || value === "matrix" || value === "rejects" || value === "documents";
}

const MATRIX_STATUS_TONE: Record<string, string> = {
  responded: "ok",
  partial: "warn",
  must_fix: "bad",
  unverifiable: "warn",
  not_required: "muted",
};

const FACT_STATE: Record<string, string> = {
  ok: "已核验",
  unverifiable: "无法核验",
  missing: "未找到",
};

const SCORE_KIND: Record<string, string> = {
  score: "评分",
  veto: "否决",
  rule: "规则",
};

export default function Facts() {
  const { id } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const { tender, reload } = useTender(id);
  const requestedTab = searchParams.get("tab");
  const [tab, setTab] = useState<Tab>(isTab(requestedTab) ? requestedTab : "facts");
  useEffect(() => {
    if (isTab(requestedTab)) setTab(requestedTab);
  }, [requestedTab]);

  function selectTab(next: Tab) {
    setTab(next);
    const params = new URLSearchParams(searchParams);
    if (next === "facts") params.delete("tab");
    else params.set("tab", next);
    setSearchParams(params, { replace: true });
  }

  const [facts, setFacts] = useState<Fact[]>([]);
  const [scores, setScores] = useState<Score[]>([]);
  const [rejects, setRejects] = useState<Reject[]>([]);
  const [sc, setSc] = useState<SelfCheckReport | null>(null);
  const [matrixData, setMatrixData] = useState<ScoreMatrix | null>(null);
  const [conflictCount, setConflictCount] = useState(0);
  const [checklist, setChecklist] = useState<BidderChecklist | null>(null);
  const [checklistDismissed, setChecklistDismissed] = useState(false);
  const [showChecklistAll, setShowChecklistAll] = useState(false);
  const [matrixFilter, setMatrixFilter] = useState<MatrixFilter>("all");
  const [keyword, setKeyword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [jobId, setJobId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const reloadData = () => {
    if (!id) return Promise.resolve();
    return Promise.all([
      api.facts(id),
      api.scores(id),
      api.rejects(id),
      api.selfcheck(id),
      api.scoreMatrix(id).catch(() => null),
      api.clarifyConsistency(id).catch(() => null),
      api.bidderChecklist(id).catch(() => null),
    ])
      .then(([f, s, r, selfcheck, m, consistency, cl]) => {
        setFacts(f);
        setScores(s);
        setRejects(r);
        setSc(selfcheck);
        setMatrixData(m);
        setConflictCount(consistency?.summary?.conflict ?? 0);
        setChecklist(cl);
        try {
          setChecklistDismissed(localStorage.getItem(`bidder_checklist_ack_${id}`) === "1");
        } catch {
          setChecklistDismissed(false);
        }
      })
      .catch((e) => setError((e as Error).message));
  };

  useEffect(() => {
    if (!id) return;
    setLoading(true);
    void reloadData().finally(() => setLoading(false));
  }, [id]);

  const job = useJob(jobId, (done) => {
    setJobId(null);
    reloadData();
    reload();
    setNote(
      done.status === "done"
        ? `${tab === "documents" ? "台账" : MODULE_OF_TAB[tab].label}已重跑，台账与检查已更新。`
        : done.status === "cancelled"
          ? "已停止，台账未变。"
          : `重跑失败：${done.error ?? "未知错误"}`,
    );
  });

  async function rerunModule() {
    if (!id || tab === "documents") return;
    const target = MODULE_OF_TAB[tab];
    if (!confirm(`重跑「${target.label}」抽取会覆盖当前这一段台账，继续？`)) return;
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const next = await api.rerunExtract(id, target.module);
      setJobId(next.id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const kw = keyword.trim();
  const hit = (text: string) => !kw || text.includes(kw);
  const okFacts = facts.filter((f) => f.state === "ok").length;
  const scoreCount = scores.filter((s) => s.kind === "score").length;
  const vetoCount = scores.filter((s) => s.kind === "veto").length;
  const ruleCount = scores.filter((s) => s.kind === "rule").length;
  const scoreTotal = scores.reduce(
    (sum, s) => sum + (s.kind === "score" && s.max_score ? s.max_score : 0),
    0,
  );
  const openingRejects = rejects.filter((r) => r.stage === "opening").length;
  const matrixItems = matrixData?.items ?? [];
  const mstats = matrixData?.stats;
  const activeModule = tab === "documents" ? null : MODULE_OF_TAB[tab];
  const matrixShown = matrixItems.filter((i) => {
    if (matrixFilter !== "all" && i.status !== matrixFilter) return false;
    return !kw || hit(i.factor) || hit(i.standard) || hit(i.primary_section_title) || hit(i.reason);
  });

  const openChecklistItems = (checklist?.items ?? []).filter((i) => i.status !== "ok");
  const checklistShown = showChecklistAll ? (checklist?.items ?? []) : openChecklistItems;

  return (
    <div className="page">
      <TenderHeader tender={tender} active="facts" />

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <section className="facts-overview" aria-label="读标概览">
        <div className="ov-card">
          <span className="ov-icon blue">
            <IconBook />
          </span>
          <div>
            <small>台账事实</small>
            <strong>{facts.length}</strong>
            <em>{okFacts} 条已核验原文</em>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon green">
            <IconChart />
          </span>
          <div>
            <small>评审因素</small>
            <strong>{scores.length}</strong>
            <em>
              {scoreCount} 项评分 · 合计 {scoreTotal || "—"} 分
            </em>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon red">
            <IconShield />
          </span>
          <div>
            <small>否决条款</small>
            <strong>{rejects.length}</strong>
            <em>{openingRejects} 条开标判无效</em>
          </div>
        </div>
        <div className="ov-card">
          <span className={`ov-icon ${sc && sc.findings.length ? "warn" : "green"}`}>
            <IconAlert />
          </span>
          <div>
            <small>读标自检</small>
            <strong>{sc ? sc.findings.length : "—"}</strong>
            <em>
              {sc
                ? `${sc.checked_pages} 页核到 ${Object.values(sc.hits).reduce((a, b) => a + b, 0)} 处取值${
                    sc.findings.length ? ` · ${sc.findings.length} 处矛盾待确认` : "，未见矛盾"
                  }`
                : "未见前后矛盾"}
            </em>
          </div>
        </div>
      </section>

      {conflictCount > 0 && (
        <div className="alert warn doc-conflict-banner">
          <span>澄清 / 更正与主文件有 {conflictCount} 个字段冲突，请以最新文件为准。</span>
          <button className="link small" onClick={() => selectTab("documents")}>
            查看澄清与更正 →
          </button>
        </div>
      )}

      {checklist && !checklist.ready && !checklistDismissed && (
        <section className="panel checklist-panel">
          <header className="panel-head">
            <div>
              <h2>
                <IconAlert width={18} height={18} /> 投标资料补充清单
                <span className="status-chip warn">{checklist.summary.replace(/^资料补充清单：/, "")}</span>
              </h2>
              <p className="muted small">
                按本项目招标要求核对「企业资料库 · 投标人资料」；补全后再写作可避免编造业绩、人员或资质。
              </p>
            </div>
            <div className="checklist-actions">
              <button className="ghost small" onClick={() => setShowChecklistAll((v) => !v)}>
                {showChecklistAll ? "只看缺口" : "查看全部"}
              </button>
              <button
                className="ghost small"
                onClick={() => {
                  setChecklistDismissed(true);
                  try {
                    localStorage.setItem(`bidder_checklist_ack_${id}`, "1");
                  } catch {
                    /* ignore */
                  }
                }}
              >
                知道了，按现有资料继续
              </button>
            </div>
          </header>
          <div className="checklist-list">
            {checklistShown.map((item) => {
              const tone = item.status === "risk" ? "bad" : item.level === "must" ? "warn" : "muted";
              const stLabel =
                item.status === "ok" ? "已具备" : item.status === "risk" ? "适用性风险" : item.level === "must" ? "必须补" : "建议补";
              const to =
                item.action_tab === "quote"
                  ? `/tenders/${id}/workflow`
                  : `/bidder?tab=${item.action_tab}`;
              return (
                <div className={`checklist-row${item.status === "ok" ? " ok" : ""}`} key={item.key}>
                  <span className={`status-chip ${tone}`}>{stLabel}</span>
                  <div className="checklist-main">
                    <strong>{item.label}</strong>
                    <small>{item.detail}</small>
                  </div>
                  <small className="checklist-source muted">{item.source}</small>
                  {item.status !== "ok" && (
                    <Link className="ghost small checklist-link" to={to}>
                      {item.action_tab === "quote" ? "去录报价" : "去补充"}
                    </Link>
                  )}
                </div>
              );
            })}
            {openChecklistItems.length === 0 && <p className="empty">清单项已全部具备。</p>}
          </div>
        </section>
      )}

      <div className="subbar">
        <div className="segmented">
          <button className={tab === "facts" ? "on" : ""} onClick={() => selectTab("facts")}>
            事实台账 <span>{facts.length}</span>
          </button>
          <button className={tab === "scores" ? "on" : ""} onClick={() => selectTab("scores")}>
            评审因素 <span>{scores.length}</span>
          </button>
          <button className={tab === "matrix" ? "on" : ""} onClick={() => selectTab("matrix")}>
            响应矩阵 <span>{scoreCount}</span>
          </button>
          <button className={tab === "rejects" ? "on" : ""} onClick={() => selectTab("rejects")}>
            否决清单 <span>{rejects.length}</span>
          </button>
          <button className={tab === "documents" ? "on" : ""} onClick={() => selectTab("documents")}>
            澄清与更正 {conflictCount > 0 && <span>{conflictCount}</span>}
          </button>
        </div>
        {activeModule && (
          <>
            <button
              className="ghost"
              disabled={busy || !!jobId}
              onClick={() => void rerunModule()}
              title="只重跑当前分段，合并回台账后重算检查"
            >
              {jobId ? `重跑${activeModule.label}中…` : `重跑${activeModule.label}`}
            </button>
            <input
              className="search"
              placeholder="筛选关键词"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
            />
          </>
        )}
      </div>

      {job && activeModule && (
        <div className="alert info job-banner">
          <div className="job-line">
            <span>正在重跑{activeModule.label}</span>
            <span className="mono">{job.progress}%</span>
          </div>
          <div className="progress">
            <div className="bar" style={{ width: `${job.progress}%` }} />
          </div>
        </div>
      )}

      {tab !== "documents" && sc && sc.findings.length > 0 && (
        <section className="panel selfcheck">
          <div className="selfcheck-head">
            <div>
              <strong>读标自检 · {sc.findings.length} 处前后矛盾待确认</strong>
              <span className="muted">
                {sc.checked_pages} 页核到 {Object.values(sc.hits).reduce((a, b) => a + b, 0)} 处取值
              </span>
            </div>
            <span className="tag warn">{sc.findings.length} 处矛盾</span>
          </div>
          <ul className="selfcheck-list">
            {sc.findings.map((f) => (
              <li key={f.key}>
                <div className="selfcheck-title">{f.title}</div>
                <ol>
                  {f.items.map((it, i) => (
                    <li key={`${f.key}-${i}`}>
                      <span className="mono">p{it.page}</span>{" "}
                      <span className="selfcheck-value">{it.value}</span>
                      <div className="selfcheck-quote">{it.quote}</div>
                    </li>
                  ))}
                </ol>
                {f.note && <div className="selfcheck-note">{f.note}</div>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {tab === "documents" ? (
        <DocumentsContent
          onChanged={() => {
            void reloadData();
            reload();
          }}
        />
      ) : loading ? (
        <p className="empty">加载中…</p>
      ) : (
        <section className="panel">
          {tab === "facts" && (
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 190 }}>字段</th>
                  <th>值</th>
                  <th className="num" style={{ width: 70 }}>
                    页码
                  </th>
                  <th style={{ width: 100 }}>状态</th>
                </tr>
              </thead>
              <tbody>
                {facts
                  .filter((f) => hit(f.fact_key) || hit(f.value))
                  .map((f) => (
                    <tr key={f.fact_key}>
                      <td className="mono muted">{f.fact_key}</td>
                      <td>
                        {f.value}
                        {f.unit && <span className="muted"> {f.unit}</span>}
                      </td>
                      <td className="num muted">
                        {id ? <SourcePageLink tenderId={id} page={f.page} quote={f.source_quote ?? f.value} /> : (f.page ?? "—")}
                      </td>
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

          {tab === "scores" && (
            <>
            {scores.length > 0 && (
              <div className="kind-dist">
                <div className="kind-bar">
                  {scoreCount > 0 && (
                    <span className="seg score" style={{ width: `${(scoreCount / scores.length) * 100}%` }} />
                  )}
                  {vetoCount > 0 && (
                    <span className="seg veto" style={{ width: `${(vetoCount / scores.length) * 100}%` }} />
                  )}
                  {ruleCount > 0 && (
                    <span className="seg rule" style={{ width: `${(ruleCount / scores.length) * 100}%` }} />
                  )}
                </div>
                <div className="legend">
                  <span>
                    <i className="dot score" /> 评分项 {scoreCount} 条（合计 {scoreTotal || "—"} 分）
                  </span>
                  <span>
                    <i className="dot veto" /> 否决项 {vetoCount} 条
                  </span>
                  <span>
                    <i className="dot rule" /> 规则项 {ruleCount} 条
                  </span>
                </div>
              </div>
            )}
            <table className="table">
              <thead>
                <tr>
                  <th className="num" style={{ width: 50 }}>
                    #
                  </th>
                  <th style={{ width: 64 }}>类型</th>
                  <th style={{ width: 220 }}>评审因素</th>
                  <th>评审标准</th>
                  <th className="num" style={{ width: 70 }}>
                    分值
                  </th>
                  <th className="num" style={{ width: 70 }}>
                    页码
                  </th>
                </tr>
              </thead>
              <tbody>
                {scores
                  .filter((s) => hit(s.factor) || hit(s.standard))
                  .map((s) => (
                    <tr key={s.seq}>
                      <td className="num muted">{s.seq}</td>
                      <td>
                        <span className={`badge ${s.kind === "score" ? "info" : "muted"}`}>
                          {SCORE_KIND[s.kind] ?? s.kind}
                        </span>
                      </td>
                      <td>{s.factor}</td>
                      <td className="pre">{s.standard}</td>
                      <td className="num">{s.max_score ?? "—"}</td>
                      <td className="num muted">
                        {id ? <SourcePageLink tenderId={id} page={s.page} quote={s.standard || s.factor} /> : (s.page ?? "—")}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
            </>
          )}

          {tab === "matrix" && (
            <>
              {!matrixData ? (
                <p className="empty">响应矩阵加载失败，请稍后重试。</p>
              ) : matrixItems.length === 0 ? (
                <p className="empty">还没有评分项，无法生成响应矩阵。</p>
              ) : (
                <>
                  <div className="matrix-stats">
                    <div className="matrix-stat">
                      <small>评分项合计</small>
                      <strong>{mstats?.score_total ?? 0} 分</strong>
                      <em>
                        {mstats?.missing_score ? `${mstats.missing_score} 项缺分值` : "分值已全部抽到"}
                        {mstats?.hundred_scale_ok === false ? " · 非百分制，请核对" : ""}
                      </em>
                    </div>
                    <div className="matrix-stat ok">
                      <small>已响应覆盖</small>
                      <strong>{Math.round((mstats?.coverage_rate ?? 0) * 100)}%</strong>
                      <em>
                        {mstats?.responded ?? 0} / {mstats?.required ?? 0} 项有对应章节
                      </em>
                    </div>
                    <div className="matrix-stat">
                      <small>已响应分值</small>
                      <strong>
                        {mstats?.responded_value ?? 0}
                        <span className="muted small"> / {mstats?.score_total ?? 0}</span>
                      </strong>
                      <em>覆盖偏低 {mstats?.partial ?? 0} 项 · {mstats?.partial_value ?? 0} 分</em>
                    </div>
                    <div className={`matrix-stat ${mstats?.must_fix ? "bad" : "ok"}`}>
                      <small>必须修 / 无法核验</small>
                      <strong>
                        {mstats?.must_fix ?? 0} <span className="muted">/</span> {mstats?.unverifiable ?? 0}
                      </strong>
                      <em>程序说明 {mstats?.not_required ?? 0} 项不需应答</em>
                    </div>
                  </div>
                  <div className="matrix-toolbar">
                    <div className="segmented small">
                      {(
                        [
                          ["all", "全部", matrixItems.length],
                          ["must_fix", "必须修", mstats?.must_fix ?? 0],
                          ["unverifiable", "无法核验", mstats?.unverifiable ?? 0],
                          ["partial", "覆盖偏低", mstats?.partial ?? 0],
                          ["responded", "已响应", mstats?.responded ?? 0],
                        ] as [MatrixFilter, string, number][]
                      ).map(([key, label, count]) => (
                        <button
                          key={key}
                          className={matrixFilter === key ? "on" : ""}
                          onClick={() => setMatrixFilter(key)}
                        >
                          {label} <span>{count}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                  {matrixShown.length === 0 ? (
                    <p className="empty">当前筛选下没有评分项。</p>
                  ) : (
                    <table className="table matrix-table">
                      <thead>
                        <tr>
                          <th className="num" style={{ width: 44 }}>#</th>
                          <th style={{ width: 190 }}>评分因素 / 标准</th>
                          <th className="num" style={{ width: 54 }}>分值</th>
                          <th style={{ width: 190 }}>对应章节</th>
                          <th style={{ width: 86 }}>状态</th>
                          <th style={{ width: 96 }}>关键词覆盖</th>
                          <th>说明 / 关联规则</th>
                        </tr>
                      </thead>
                      <tbody>
                        {matrixShown.map((it) => (
                          <tr key={it.seq}>
                            <td className="num muted">{it.seq}</td>
                            <td>
                              <strong>{it.factor}</strong>
                              {it.standard && (
                                <div className="muted small matrix-standard" title={it.standard}>
                                  {it.standard}
                                </div>
                              )}
                            </td>
                            <td className="num">{it.max_score ?? "—"}</td>
                            <td>
                              {it.primary_section_id ? (
                                <Link
                                  className="section-jump"
                                  to={`/tenders/${id}/outline?section=${it.primary_section_id}`}
                                >
                                  第 {it.primary_section_seq} 章《{it.primary_section_title}》
                                </Link>
                              ) : (
                                <span className="muted">未映射章节</span>
                              )}
                            </td>
                            <td>
                              <span className={`badge ${MATRIX_STATUS_TONE[it.status] ?? "muted"}`}>
                                {it.status_label}
                              </span>
                            </td>
                            <td>
                              <div className="cov-cell">
                                <div className="cov-track">
                                  <span style={{ width: `${Math.round(it.coverage * 100)}%` }} />
                                </div>
                                <small>{Math.round(it.coverage * 100)}%</small>
                              </div>
                              {it.matched_keywords.length > 0 && (
                                <div className="muted small" title={it.matched_keywords.join("、")}>
                                  命中：{it.matched_keywords.slice(0, 2).join("、")}
                                </div>
                              )}
                            </td>
                            <td>
                              <div className="matrix-reason">{it.reason}</div>
                              {it.related_rules.length > 0 && (
                                <div className="matrix-rules">
                                  {it.related_rules.map((r, k) => (
                                    <span
                                      key={`${r.rule_id}-${k}`}
                                      className={`badge ${r.state === "must_fix" ? "bad" : r.state === "unverifiable" ? "warn" : "muted"}`}
                                      title={r.message}
                                    >
                                      {r.rule_id} {r.state === "must_fix" ? "必须修" : r.state === "unverifiable" ? "无法核验" : r.state}
                                    </span>
                                  ))}
                                </div>
                              )}
                              {id && it.page ? (
                                <div className="small">
                                  <SourcePageLink tenderId={id} page={it.page} quote={it.factor} />
                                </div>
                              ) : null}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </>
              )}
            </>
          )}

          {tab === "rejects" && (
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 96 }}>阶段</th>
                  <th>否决条款</th>
                  <th style={{ width: 320 }}>原文</th>
                  <th className="num" style={{ width: 70 }}>
                    页码
                  </th>
                </tr>
              </thead>
              <tbody>
                {rejects
                  .filter((r) => hit(r.clause) || hit(r.source_quote ?? ""))
                  .map((r) => (
                    <tr key={r.id}>
                      <td>
                        <span className={`badge ${r.stage === "opening" ? "bad" : "warn"}`}>
                          {r.stage === "opening" ? "开标判无效" : "评审否决"}
                        </span>
                      </td>
                      <td>{r.clause}</td>
                      <td className="muted pre quote">{r.source_quote || "—"}</td>
                      <td className="num muted">
                        {id ? <SourcePageLink tenderId={id} page={r.page} quote={r.source_quote} /> : (r.page ?? "—")}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </div>
  );
}
