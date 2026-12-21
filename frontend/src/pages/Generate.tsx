import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE, fmtTime } from "../format";
import Pipeline from "../components/Pipeline";
import { useJob } from "../useJob";
import BidCheck from "./BidCheck";

type GenerateTab = "write" | "bidcheck";

export default function Generate() {
  const [searchParams, setSearchParams] = useSearchParams();
  const tab: GenerateTab = searchParams.get("tab") === "bidcheck" ? "bidcheck" : "write";
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [mode, setMode] = useState<"assist" | "auto">("assist");
  const [lastTenderId, setLastTenderId] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const job = useJob(jobId, () => {
    setJobId(null);
    void load();
  });

  async function load() {
    try {
      setTenders(await api.list());
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function stopJob(id: string) {
    try {
      const result = await api.cancelJob(id);
      if (!result.cancelled) {
        setError(null);
      }
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  function switchTab(next: GenerateTab) {
    setSearchParams(next === "bidcheck" ? { tab: "bidcheck" } : {});
  }

  async function remove(id: string, filename: string) {
    if (!window.confirm(`把「${filename}」移进回收站？可以在回收站里恢复或彻底删除。`)) {
      return;
    }
    setError(null);
    try {
      await api.deleteTender(id);
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function upload(file?: File | null) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setError("只支持 PDF 招标文件");
      return;
    }
    setError(null);
    setUploading(true);
    try {
      const { tender, job: nextJob } = await api.upload(file, mode);
      setJobId(nextJob.id);
      setLastTenderId(tender.id);
      setTenders((prev) => [tender, ...prev.filter((t) => t.id !== tender.id)]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
    }
  }

  const readyCount = tenders.filter((t) => t.status === "ready").length;

  return (
    <div className="page">
      <header className="generate-head">
        <div>
          <p className="eyebrow">标书工作台 · 写标与体检</p>
          <h1>标书生成</h1>
          <p className="lede">从招标文件生成可编辑标书草稿，或对手头已有的标书做一次合规体检。</p>
        </div>
        <div className="subtab-bar" role="tablist" aria-label="标书生成方式">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "write"}
            className={`subtab${tab === "write" ? " active" : ""}`}
            onClick={() => switchTab("write")}
          >
            招标文件生成
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "bidcheck"}
            className={`subtab${tab === "bidcheck" ? " active" : ""}`}
            onClick={() => switchTab("bidcheck")}
          >
            已有标书体检
          </button>
        </div>
      </header>

      {tab === "bidcheck" ? (
        <BidCheck embedded />
      ) : (
        <>
          <section className="hero home-hero generate-hero">
            <div>
              <p className="eyebrow">招标文件 → 标书草稿 → 合规体检</p>
              <h2>上传招标文件，生成并自查标书</h2>
              <p className="lede">
                自动提炼台账、评分项与否决条款，按大纲写出可编辑草稿，再用 24 条规则检查并回溯原文页码。
              </p>
            </div>
            <div className="upload-side">
              <p className="upload-mode-label">写初稿方式（只影响初稿生成，检查出的问题可到「检查与修复」让 AI 辅助修复）</p>
              <div className="upload-mode" role="radiogroup" aria-label="写初稿方式">
                <button
                  type="button"
                  role="radio"
                  aria-checked={mode === "assist"}
                  className={mode === "assist" ? "upload-mode-opt active" : "upload-mode-opt"}
                  onClick={() => setMode("assist")}
                >
                  <strong>AI 辅助写标</strong>
                  <small>生成初稿与检查，逐章人工调整</small>
                </button>
                <button
                  type="button"
                  role="radio"
                  aria-checked={mode === "auto"}
                  className={mode === "auto" ? "upload-mode-opt active" : "upload-mode-opt"}
                  onClick={() => setMode("auto")}
                >
                  <strong>全 AI 自动写标</strong>
                  <small>自动写初稿 + 自动处理审查与修复循环</small>
                </button>
              </div>
              <div
                className={`dropzone ${dragging ? "dragging" : ""}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  void upload(e.dataTransfer.files?.[0]);
                }}
                onClick={() => inputRef.current?.click()}
              >
                <input
                  ref={inputRef}
                  type="file"
                  accept="application/pdf"
                  hidden
                  onChange={(e) => {
                    void upload(e.target.files?.[0]);
                    e.target.value = "";
                  }}
                />
                <span className="drop-icon">PDF</span>
                <strong>{uploading ? "正在上传…" : "拖入招标文件，或点击选择"}</strong>
                <small>单个 PDF，120MB 以内{mode === "auto" ? " · 自动流程随后在后台启动" : ""}</small>
              </div>
            </div>
          </section>

          {error && <div className="alert bad">{error}</div>}

          {job && (
            <div className="alert info job-banner">
              <div className="job-line">
                <span>{job.kind === "workflow" ? "AI 自动写标流程运行中" : "正在处理"}</span>
                <span className="mono">{job.progress}%</span>
              </div>
              <div className="progress">
                <div className="bar" style={{ width: `${job.progress}%` }} />
              </div>
              <small>
                {job.status === "pending" && "已入队，等待 worker 领取…"}
                {job.status === "running" &&
                  (job.kind === "workflow" ? "主控正在推进各阶段，可进入项目查看流程" : "正在处理，进度按阶段更新…")}
                {job.status === "failed" && `失败：${job.error ?? "未知原因"}`}
              </small>
              <div className="job-actions">
                {job.kind === "workflow" && lastTenderId && (
                  <Link className="button ghost small" to={`/tenders/${lastTenderId}/workflow`}>
                    查看 AI 自动处理
                  </Link>
                )}
                {(job.status === "pending" || job.status === "running") && (
                  <button className="button ghost small" onClick={() => void stopJob(job.id)}>
                    {job.status === "running" ? "停止（当前步骤结束后生效）" : "取消排队"}
                  </button>
                )}
              </div>
            </div>
          )}

          <section className="panel">
            <header className="panel-head">
              <div>
                <h2>写标项目</h2>
                <p className="muted small">
                  {tenders.length} 个项目 · {readyCount} 个已就绪
                </p>
              </div>
              <button className="ghost" onClick={() => void load()}>
                刷新
              </button>
            </header>

            {tenders.length === 0 ? (
              <p className="empty">还没有项目，先上传一份招标 PDF。</p>
            ) : (
              <table className="table">
                <thead>
                  <tr>
                    <th>招标文件</th>
                    <th>状态</th>
                    <th className="num">章节</th>
                    <th className="num">问题</th>
                    <th>处理进度</th>
                    <th>创建</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {tenders.map((t) => {
                    const activeJob =
                      t.job && (t.job.status === "running" || t.job.status === "pending") ? t.job : null;
                    return (
                      <tr key={t.id}>
                        <td>
                          <Link to={`/tenders/${t.id}/facts`} className="file">
                            {t.filename}
                          </Link>
                          <div className="muted small">{t.counts.pages || "—"} 页</div>
                        </td>
                        <td>
                          <span className={`badge ${STATUS_TONE[t.status] ?? "muted"}`}>
                            {STATUS_TEXT[t.status] ?? t.status}
                          </span>
                        </td>
                        <td className="num">{t.counts.sections || "—"}</td>
                        <td className="num">
                          {t.counts.issues ? (
                            <>
                              {t.counts.issues}
                              {t.counts.must_fix > 0 && <em className="warn"> · {t.counts.must_fix} 修</em>}
                            </>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td>
                          <Pipeline tender={t} compact />
                        </td>
                        <td className="muted">{fmtTime(t.created_at)}</td>
                        <td className="actions">
                          {activeJob && (
                            <>
                              <button className="link" onClick={() => setJobId(activeJob.id)}>
                                进度
                              </button>
                              <button className="link" onClick={() => void stopJob(activeJob.id)}>
                                停止
                              </button>
                            </>
                          )}
                          {t.counts.sections > 0 && (
                            <Link to={`/tenders/${t.id}/facts`}>进入</Link>
                          )}
                          {!activeJob && (
                            <button className="link danger" onClick={() => void remove(t.id, t.filename)}>
                              删除
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
    </div>
  );
}