import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, type Fact, type Reject, type Score, type SelfCheckReport } from "../api";
import { IconAlert, IconBook, IconChart, IconShield } from "../components/Icons";
import TenderHeader from "../components/TenderHeader";
import { useJob } from "../useJob";
import { useTender } from "../useTender";

type Tab = "facts" | "scores" | "rejects";

const MODULE_OF_TAB: Record<Tab, { module: string; label: string }> = {
  facts: { module: "basic", label: "项目信息" },
  scores: { module: "scoring", label: "评分" },
  rejects: { module: "reject", label: "否决" },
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
  const { tender, reload } = useTender(id);
  const [tab, setTab] = useState<Tab>("facts");
  const [facts, setFacts] = useState<Fact[]>([]);
  const [scores, setScores] = useState<Score[]>([]);
  const [rejects, setRejects] = useState<Reject[]>([]);
  const [sc, setSc] = useState<SelfCheckReport | null>(null);
  const [keyword, setKeyword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [jobId, setJobId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const reloadData = () => {
    if (!id) return Promise.resolve();
    return Promise.all([api.facts(id), api.scores(id), api.rejects(id), api.selfcheck(id)])
      .then(([f, s, r, selfcheck]) => {
        setFacts(f);
        setScores(s);
        setRejects(r);
        setSc(selfcheck);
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
        ? `${MODULE_OF_TAB[tab].label}已重跑，台账与检查已更新。`
        : done.status === "cancelled"
          ? "已停止，台账未变。"
          : `重跑失败：${done.error ?? "未知错误"}`,
    );
  });

  async function rerunModule() {
    if (!id) return;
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
            <em>{sc && sc.findings.length ? "处前后矛盾待确认" : "未见前后矛盾"}</em>
          </div>
        </div>
      </section>

      <div className="subbar">
        <div className="segmented">
          <button className={tab === "facts" ? "on" : ""} onClick={() => setTab("facts")}>
            事实台账 <span>{facts.length}</span>
          </button>
          <button className={tab === "scores" ? "on" : ""} onClick={() => setTab("scores")}>
            评审因素 <span>{scores.length}</span>
          </button>
          <button className={tab === "rejects" ? "on" : ""} onClick={() => setTab("rejects")}>
            否决清单 <span>{rejects.length}</span>
          </button>
        </div>
        <button
          className="ghost"
          disabled={busy || !!jobId}
          onClick={() => void rerunModule()}
          title="只重跑当前分段，合并回台账后重算检查"
        >
          {jobId ? `重跑${MODULE_OF_TAB[tab].label}中…` : `重跑${MODULE_OF_TAB[tab].label}`}
        </button>
        <input
          className="search"
          placeholder="筛选关键词"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
        />
      </div>

      {job && (
        <div className="alert info job-banner">
          <div className="job-line">
            <span>正在重跑{MODULE_OF_TAB[tab].label}</span>
            <span className="mono">{job.progress}%</span>
          </div>
          <div className="progress">
            <div className="bar" style={{ width: `${job.progress}%` }} />
          </div>
        </div>
      )}

      {sc && (
        <section className="panel selfcheck">
          <div className="selfcheck-head">
            <div>
              <strong>读标自检</strong>
              <span className="muted">
                　招标文件自己前后对不上的地方（{sc.checked_pages} 页里核到{" "}
                {Object.values(sc.hits).reduce((a, b) => a + b, 0)} 处取值）
              </span>
            </div>
            <span className={sc.findings.length ? "tag warn" : "tag ok"}>
              {sc.findings.length ? `${sc.findings.length} 处矛盾` : "未见矛盾"}
            </span>
          </div>
          {sc.findings.length === 0 ? (
            <p className="empty">
              同一字段在全文只有一种说法。这里只查金额、期限、时间、名称、编号这类能复算的东西，
              查不出的语义矛盾（比如一处说否决、一处说扣分）不在这份清单里。
            </p>
          ) : (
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
          )}
        </section>
      )}

      {loading ? (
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
                      <td className="num muted">{f.page ?? "—"}</td>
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
                      <td className="num muted">{s.page ?? "—"}</td>
                    </tr>
                  ))}
              </tbody>
            </table>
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
                      <td className="num muted">{r.page ?? "—"}</td>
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
