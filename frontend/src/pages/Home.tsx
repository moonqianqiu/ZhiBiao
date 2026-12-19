import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE, fmtTime } from "../format";
import { IconBook, IconChart, IconDoc, IconShield, IconSpark, IconText } from "../components/Icons";
import Pipeline from "../components/Pipeline";
import { useJob } from "../useJob";

export default function Home() {
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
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

  async function remove(id: string, filename: string) {
    if (
      !window.confirm(
        `把「${filename}」移进回收站？\n章节、检查结果和成品都会保留，可以在回收站里恢复或彻底删除。`,
      )
    ) {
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
      const { tender, job } = await api.upload(file);
      setJobId(job.id);
      setTenders((prev) => [tender, ...prev.filter((t) => t.id !== tender.id)]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
    }
  }

  const totalPages = tenders.reduce((s, t) => s + (t.page_count || 0), 0);
  const totalScores = tenders.reduce((s, t) => s + (t.counts.scores || 0), 0);
  const totalWords = tenders.reduce((s, t) => s + (t.counts.words || 0), 0);
  const readyCount = tenders.filter((t) => t.status === "ready").length;

  return (
    <div className="page">
      <section className="hero">
        <div>
          <p className="eyebrow">招标文件 → 标书草稿 → 合规体检</p>
          <h1>把招标文件交给智标</h1>
          <p className="lede">
            上传 PDF，自动读出项目台账、评分项和否决条款，按模板写出整本标书，再逐条自查能不能交。
          </p>
          <div className="feature-pills">
            <span>
              <IconSpark width={14} height={14} /> 六阶段流水线
            </span>
            <span>
              <IconShield width={14} height={14} /> 24 条规则三态检查
            </span>
            <span>
              <IconBook width={14} height={14} /> 结论回溯到原文页码
            </span>
            <span>
              <IconChart width={14} height={14} /> 标书体检与红章定位
            </span>
          </div>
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
            onChange={(e) => void upload(e.target.files?.[0])}
          />
          <span className="drop-icon">PDF</span>
          <strong>{uploading ? "正在上传…" : "拖入招标文件，或点击选择"}</strong>
          <small>单个 PDF，120MB 以内；纯扫描件上传后可在项目页手动 OCR</small>
        </div>
      </section>

      {error && <div className="alert bad">{error}</div>}

      {job && (
        <div className="alert info job-banner">
          <div className="job-line">
            <span>正在处理</span>
            <span className="mono">{job.progress}%</span>
          </div>
          <div className="progress">
            <div className="bar" style={{ width: `${job.progress}%` }} />
          </div>
          <small>
            {job.status === "pending" && "已入队，等待 worker 领取…"}
            {job.status === "running" && "解析、抽取、写作、检查依次进行，进度每章刷新。"}
            {job.status === "failed" && `失败：${job.error ?? "未知原因"}`}
          </small>
          {(job.status === "pending" || job.status === "running") && (
            <button className="button ghost small" onClick={() => void stopJob(job.id)}>
              {job.status === "running" ? "停止（当前步骤结束后生效）" : "取消排队"}
            </button>
          )}
        </div>
      )}

      <section className="overview-grid" aria-label="总览">
        <div className="ov-card">
          <span className="ov-icon accent">
            <IconDoc />
          </span>
          <div>
            <small>项目</small>
            <strong>{tenders.length}</strong>
            <em>{readyCount} 个已就绪</em>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon blue">
            <IconBook />
          </span>
          <div>
            <small>招标原文</small>
            <strong>{totalPages.toLocaleString()}</strong>
            <em>页已解析入台账</em>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon green">
            <IconChart />
          </span>
          <div>
            <small>评审因素</small>
            <strong>{totalScores}</strong>
            <em>含评分 / 否决 / 规则</em>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon purple">
            <IconText />
          </span>
          <div>
            <small>已生成正文</small>
            <strong>{totalWords.toLocaleString()}</strong>
            <em>字（可编辑草稿）</em>
          </div>
        </div>
      </section>

      <section className="panel">
        <header className="panel-head">
          <h2>项目列表</h2>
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
                <th className="num">页数</th>
                <th className="num">章节</th>
                <th className="num">问题</th>
                <th>流水线</th>
                <th>创建</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {tenders.map((t) => (
                <tr key={t.id}>
                  <td>
                    <Link to={`/tenders/${t.id}/facts`} className="file">
                      {t.filename}
                    </Link>
                  </td>
                  <td>
                    <span className={`badge ${STATUS_TONE[t.status] ?? "muted"}`}>
                      {STATUS_TEXT[t.status] ?? t.status}
                    </span>
                  </td>
                  <td className="num">{t.counts.pages || "—"}</td>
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
                    {t.counts.sections > 0 && (
                      <>
                        <Link to={`/tenders/${t.id}/facts`}>台账</Link>
                        <Link to={`/tenders/${t.id}/outline`}>大纲</Link>
                        <Link to={`/tenders/${t.id}/check`}>检查</Link>
                        <Link to={`/tenders/${t.id}/documents`}>附件</Link>
                        <Link to={`/tenders/${t.id}/decision`}>决策单</Link>
                      </>
                    )}
                    {t.job && (t.job.status === "running" || t.job.status === "pending") && (
                      <>
                        <button className="link" onClick={() => setJobId(t.job!.id)}>
                          进度
                        </button>
                        <button className="link" onClick={() => void stopJob(t.job!.id)}>
                          停止
                        </button>
                      </>
                    )}
                    {!t.job || (t.job.status !== "running" && t.job.status !== "pending") ? (
                      <button
                        className="link danger"
                        onClick={() => void remove(t.id, t.filename)}
                      >
                        删除
                      </button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
