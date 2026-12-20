import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type ReviewFinding, type ReviewReport, type Section } from "../api";
import { useJob } from "../useJob";

type Sev = "all" | "high" | "medium" | "low";

const SEV_TEXT: Record<string, string> = { high: "高", medium: "中", low: "低" };
const SEV_TONE: Record<string, string> = { high: "bad", medium: "warn", low: "info" };

export default function ReviewPanel({
  tenderId,
  sections,
}: {
  tenderId: string;
  sections: Section[];
}) {
  const [report, setReport] = useState<ReviewReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [sev, setSev] = useState<Sev>("all");

  async function load() {
    try {
      setReport(await api.review(tenderId));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setLoading(true);
    setError(null);
    setNote(null);
    setSev("all");
    void load();
  }, [tenderId]);

  const job = useJob(jobId, (done) => {
    setJobId(null);
    setStarting(false);
    if (done.status === "done") {
      setNote("独立审查完成。");
      void load();
    } else if (done.status === "failed") {
      setError(`审查失败：${done.error || "未知错误"}`);
    } else {
      setNote("已停止审查。");
    }
  });
  const running = !!job && (job.status === "pending" || job.status === "running");

  async function start() {
    if (starting || jobId) return;
    setStarting(true);
    setError(null);
    setNote(null);
    try {
      const next = await api.startReview(tenderId);
      setJobId(next.id);
    } catch (e) {
      setError((e as Error).message);
      setStarting(false);
    }
  }

  const findings: ReviewFinding[] = report?.findings ?? [];
  const counts = {
    high: findings.filter((f) => f.severity === "high").length,
    medium: findings.filter((f) => f.severity === "medium").length,
    low: findings.filter((f) => f.severity === "low").length,
  };
  const shown = findings.filter((f) => sev === "all" || f.severity === sev);
  const sectionBySeq = new Map(sections.map((s) => [s.seq, s]));
  const stats = report?.stats;

  return (
    <section className="panel review-panel">
      <header className="panel-head review-head">
        <div>
          <h2>独立审查</h2>
          <p className="muted small">
            {report?.at
              ? `${report.at} 完成${report.model ? ` · ${report.model}` : ""}`
              : "与写作分开上下文，只给修改建议，不改正文"}
          </p>
        </div>
        <div className="export-actions">
          {report?.at && findings.length > 0 && (
            <span className="review-stat-pill">
              高 {counts.high} · 中 {counts.medium} · 低 {counts.low}
            </span>
          )}
          <button
            className="primary"
            disabled={loading || starting || !!jobId}
            onClick={() => void start()}
          >
            {jobId ? "审查中…" : report?.at ? "重新审查" : "开始审查"}
          </button>
        </div>
      </header>

      {job && running && (
        <div className="alert info job-banner review-progress">
          <div className="job-line">
            <span>{job.status === "pending" ? "等待 worker 领取…" : "正在独立复核成稿"}</span>
            <span className="mono">{job.progress}%</span>
          </div>
          <div className="progress">
            <div className="bar" style={{ width: `${job.progress}%` }} />
          </div>
        </div>
      )}
      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}
      {report?.stale && (
        <div className="alert info review-stale">
          正文在审查后发生了变更，结果仅供参考，建议重新审查。
        </div>
      )}

      {loading ? (
        <p className="empty">加载中…</p>
      ) : !report?.at ? (
        <div className="review-empty">
          <strong>还没有审查结果</strong>
          <p className="muted small">
            通读成稿，从响应深度、逻辑结构、前后一致、空泛套话和台账一致性给出修改建议。
          </p>
        </div>
      ) : findings.length === 0 ? (
        <div className="review-empty">
          <strong>未发现明显问题。</strong>
          <p className="muted small">
            已复核 {stats?.sections ?? "—"} 章 / {(stats?.chars ?? 0).toLocaleString()} 字
            {stats?.batches ? ` · ${stats.batches} 批` : ""}
          </p>
        </div>
      ) : (
        <>
          <div className="review-toolbar">
            <div className="segmented small">
              {(
                [
                  ["all", "全部", findings.length],
                  ["high", "高", counts.high],
                  ["medium", "中", counts.medium],
                  ["low", "低", counts.low],
                ] as [Sev, string, number][]
              ).map(([key, label, count]) => (
                <button
                  key={key}
                  className={sev === key ? "on" : ""}
                  onClick={() => setSev(key)}
                >
                  {label} <span>{count}</span>
                </button>
              ))}
            </div>
            <span className="muted small">共 {findings.length} 条建议，按严重度排序</span>
          </div>

          {shown.length === 0 ? (
            <p className="empty">这个严重度下没有条目。</p>
          ) : (
            <ul className="review-list">
              {shown.map((f, idx) => {
                const sec = sectionBySeq.get(f.section_seq);
                return (
                  <li key={`${f.section_seq}-${idx}`} className={`review-item ${f.severity}`}>
                    <div className="review-item-head">
                      <span className={`badge ${SEV_TONE[f.severity] ?? "muted"}`}>
                        {SEV_TEXT[f.severity] ?? f.severity}
                      </span>
                      <span className="tag review-cat">{f.category}</span>
                      <span className="muted small">
                        第 {f.section_seq} 章{sec ? `《${sec.title}》` : ""}
                      </span>
                      {sec && (
                        <Link
                          className="review-go"
                          to={`/tenders/${tenderId}/outline?section=${sec.id}`}
                        >
                          去这一章 →
                        </Link>
                      )}
                    </div>
                    {f.quote && <blockquote className="review-quote">“{f.quote}”</blockquote>}
                    <p className="review-issue">{f.issue}</p>
                    <p className="review-suggestion">
                      <span>建议</span>
                      {f.suggestion}
                    </p>
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
    </section>
  );
}