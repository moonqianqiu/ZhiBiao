import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type ExportRecord, type Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE, fmtTime } from "../format";

/** 只读访客的项目查看页：只展示项目概要与已有成品下载，不暴露任何写操作入口。 */
export default function ViewerTender() {
  const { id } = useParams();
  const [tender, setTender] = useState<Tender | null>(null);
  const [history, setHistory] = useState<ExportRecord[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!id) return;
    let alive = true;
    api
      .get(id)
      .then((t) => alive && setTender(t))
      .catch((e) => alive && setError((e as Error).message))
      .finally(() => alive && setLoading(false));
    api
      .exportHistory(id)
      .then((res) => alive && setHistory(res.items || []))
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

  return (
    <div className="page viewer-tender-page">
      <div className="viewer-tender-top">
        <Link to="/generate" className="back">
          ← 返回标书生成
        </Link>
        <span className="readonly-chip">只读访客 · 仅查看与下载</span>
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
              只读访客可查看项目概要与已有成品，不能修改内容、运行 AI 流程、上传或删除项目。
            </p>
          </section>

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
        </>
      ) : null}
    </div>
  );
}