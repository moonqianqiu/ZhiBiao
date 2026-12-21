import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, type BidderProfileSummary, type Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE, fmtTime } from "../format";
import Pipeline from "../components/Pipeline";
import { useJob } from "../useJob";
import { useRole } from "../auth";
import BidCheck from "./BidCheck";

type GenerateTab = "write" | "bidcheck";

export default function Generate() {
  const { isViewer, isAdmin } = useRole();
  const [searchParams, setSearchParams] = useSearchParams();
  const tab: GenerateTab = searchParams.get("tab") === "bidcheck" ? "bidcheck" : "write";
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [mode, setMode] = useState<"assist" | "auto">("assist");
  const [lastTenderId, setLastTenderId] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<BidderProfileSummary[]>([]);
  const [profileId, setProfileId] = useState<number | null>(null);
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

  async function loadProfiles() {
    if (isViewer) return;
    try {
      const list = await api.bidderProfiles();
      setProfiles(list);
      const selectable = isAdmin ? list : list.filter((p) => p.can_edit);
      setProfileId((prev) => {
        if (prev !== null && selectable.some((p) => p.id === prev)) return prev;
        return selectable[0]?.id ?? null;
      });
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    void load();
    void loadProfiles();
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
    if (isViewer) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setError("只支持 PDF 招标文件");
      return;
    }
    if (profileId === null) {
      setError("请先到「投标人资料」新建或复制一份自己的资料，再上传招标文件");
      return;
    }
    setError(null);
    setUploading(true);
    try {
      const { tender, job: nextJob } = await api.upload(file, mode, profileId);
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
  const selectableProfiles = isAdmin ? profiles : profiles.filter((p) => p.can_edit);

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
          {isViewer ? (
            <section className="panel readonly-banner">
              <div>
                <strong>只读访客模式</strong>
                <p className="muted small">你可以查看标书生成项目、只读查看项目内容，并下载已有成品；上传、删除、编辑与 AI 处理均已隐藏。</p>
              </div>
              <Link className="button ghost small" to="/generate?tab=bidcheck">
                查看标书体检
              </Link>
            </section>
          ) : (
          <section className="generate-workbench">
            <div className="generate-intro">
              <p className="eyebrow">招标文件 → 标书草稿 → 合规体检</p>
              <h2>上传招标文件，生成并自查标书</h2>
              <p className="lede">
                自动提炼台账、评分项与否决条款，按大纲写出可编辑草稿，再用 24 条规则检查并回溯原文页码。
              </p>
              <ol className="generate-steps" aria-label="写标流程">
                <li>
                  <span>1</span>
                  <div>
                    <strong>读标提取</strong>
                    <small>提炼关键台账、评分项与否决条款，结论保留原文页码。</small>
                  </div>
                </li>
                <li>
                  <span>2</span>
                  <div>
                    <strong>大纲写作</strong>
                    <small>按章节生成可编辑草稿，支持 AI 辅助与全自动写标。</small>
                  </div>
                </li>
                <li>
                  <span>3</span>
                  <div>
                    <strong>合规体检</strong>
                    <small>24 条规则逐项检查，支持 AI 辅助修复并回溯原文。</small>
                  </div>
                </li>
              </ol>
            </div>
            <div className="upload-side">
              <div className="upload-field">
                <div className="upload-field-head">
                  <span className="upload-field-title">写初稿方式</span>
                  <small>只影响初稿生成，检查出的问题可到「检查与修复」让 AI 辅助修复</small>
                </div>
                <div className="upload-mode" role="radiogroup" aria-label="写初稿方式">
                  <button
                    type="button"
                    role="radio"
                    aria-checked={mode === "assist"}
                    className={mode === "assist" ? "upload-mode-opt active" : "upload-mode-opt"}
                    onClick={() => setMode("assist")}
                  >
                    <span className="upload-mode-head">
                      <strong>AI 辅助写标</strong>
                      <span className="upload-mode-check" aria-hidden="true" />
                    </span>
                    <small>生成初稿与检查，逐章人工调整</small>
                  </button>
                  <button
                    type="button"
                    role="radio"
                    aria-checked={mode === "auto"}
                    className={mode === "auto" ? "upload-mode-opt active" : "upload-mode-opt"}
                    onClick={() => setMode("auto")}
                  >
                    <span className="upload-mode-head">
                      <strong>全 AI 自动写标</strong>
                      <span className="upload-mode-check" aria-hidden="true" />
                    </span>
                    <small>自动写初稿 + 自动处理审查与修复循环</small>
                  </button>
                </div>
              </div>
              <div className="upload-profile-row">
                <div className="upload-field-head">
                  <label htmlFor="generate-bidder-profile">使用的投标人资料</label>
                </div>
                <div className="upload-select-wrap">
                  <select
                    id="generate-bidder-profile"
                    value={profileId ?? ""}
                    onChange={(e) => setProfileId(e.target.value ? Number(e.target.value) : null)}
                    disabled={selectableProfiles.length === 0}
                  >
                    {(selectableProfiles.length > 0 ? selectableProfiles : []).map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name}（{p.company_name || "未填公司名"}{p.owner_name ? ` · ${p.owner_name}` : ""}）
                      </option>
                    ))}
                    {selectableProfiles.length === 0 && (
                      <option value="">你名下还没有资料</option>
                    )}
                  </select>
                </div>
                {selectableProfiles.length === 0 ? (
                  <div className="upload-profile-empty">
                    <span>先新建或复制一份自己的投标人资料，上传时才能绑定到项目。</span>
                    <Link className="button ghost small" to="/bidder">
                      去投标人资料准备
                    </Link>
                  </div>
                ) : (
                  <small className="muted upload-profile-hint">
                    项目会绑定这份资料；编辑者只能选自己名下的资料，要用他人的请先到「投标人资料」复制一份。
                  </small>
                )}
              </div>
              <div
                className={`dropzone generate-dropzone ${dragging ? "dragging" : ""}${profileId === null ? " locked" : ""}`}
                aria-disabled={profileId === null}
                onDragOver={(e) => {
                  e.preventDefault();
                  if (profileId !== null) setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  if (profileId === null) {
                    setError("请先到「投标人资料」新建或复制一份自己的资料，再上传招标文件");
                    return;
                  }
                  void upload(e.dataTransfer.files?.[0]);
                }}
                onClick={() => {
                  if (profileId === null) {
                    setError("请先到「投标人资料」新建或复制一份自己的资料，再上传招标文件");
                    return;
                  }
                  inputRef.current?.click();
                }}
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
                <span className="drop-icon" aria-hidden="true">PDF</span>
                <div className="drop-text">
                  <strong>
                    {profileId === null
                      ? "请先准备投标人资料"
                      : uploading
                        ? "正在上传…"
                        : "拖入招标文件，或点击选择"}
                  </strong>
                  <small>
                    {profileId === null
                      ? "准备好资料后即可上传 PDF 招标文件"
                      : `单个 PDF，120MB 以内${mode === "auto" ? " · 自动流程随后在后台启动" : ""}`}
                  </small>
                </div>
                <span className="drop-browse" aria-hidden="true">选择文件</span>
              </div>
            </div>
          </section>
          )}

          {error && <div className="alert bad">{error}</div>}

          {job && !isViewer && (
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
              <p className="empty">{isViewer ? "暂无可查看的标书项目。" : "还没有项目，先上传一份招标 PDF。"}</p>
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
                          <Link to={`/tenders/${t.id}/overview`} className="file">
                            {t.filename}
                          </Link>
                          <div className="muted small">
                            {t.counts.pages || "—"} 页
                            {t.bidder_profile_name ? ` · 资料：${t.bidder_profile_name}` : ""}
                            {isAdmin && t.owner_name ? ` · 归属：${t.owner_name}` : ""}
                          </div>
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
                          {isViewer ? (
                            <>
                              <Link to={`/tenders/${t.id}/overview`}>只读查看</Link>
                              {t.last_export?.file && (
                                <a href={api.exportDownloadUrl(t.id, t.last_export.file)} target="_blank" rel="noreferrer">
                                  下载成品
                                </a>
                              )}
                            </>
                          ) : (
                            <>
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
                                <Link to={`/tenders/${t.id}/overview`}>进入</Link>
                              )}
                              {!activeJob && (
                                <button className="link danger" onClick={() => void remove(t.id, t.filename)}>
                                  删除
                                </button>
                              )}
                            </>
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