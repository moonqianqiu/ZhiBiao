import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type KnowledgeDetail,
  type KnowledgeDoc,
  type KnowledgeSearchResult,
  type OcrCapabilities,
} from "../api";
import { IconBook, IconDoc, IconSpark } from "../components/Icons";
import { fmtPages, fmtTime } from "../format";

type DocTypeOption = { value: string; label: string };

function scannedPagesOf(doc: KnowledgeDoc): number[] {
  const raw = doc.meta?.scanned_pages;
  return Array.isArray(raw) ? raw.filter((n): n is number => typeof n === "number") : [];
}

function ocrPagesOf(doc: KnowledgeDoc): number[] {
  const info = doc.meta?.ocr as { pages?: unknown } | undefined;
  return Array.isArray(info?.pages) ? info!.pages.filter((n): n is number => typeof n === "number") : [];
}


function expiryStatus(raw: string): { label: string; cls: string } {
  const text = (raw || "").trim();
  if (!text) return { label: "未设有效期", cls: "muted" };
  const d = new Date(`${text.replaceAll("/", "-")}T23:59:59`);
  if (Number.isNaN(d.getTime())) return { label: "有效期格式待核", cls: "warn" };
  const today = new Date();
  if (d < today) return { label: "已过期", cls: "bad" };
  const days = Math.ceil((d.getTime() - today.getTime()) / 86400000);
  if (days <= 90) return { label: `${days} 天后到期`, cls: "warn" };
  return { label: "有效", cls: "ok" };
}

export default function KnowledgeTab({ onCountChange }: { onCountChange?: (count: number) => void }) {
  const [docs, setDocs] = useState<KnowledgeDoc[]>([]);
  const [types, setTypes] = useState<DocTypeOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [ocrCap, setOcrCap] = useState<OcrCapabilities | null>(null);

  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [docType, setDocType] = useState("technical_plan");
  const [tags, setTags] = useState("");
  const [expiryDate, setExpiryDate] = useState("");
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [detail, setDetail] = useState<KnowledgeDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const [editing, setEditing] = useState<KnowledgeDoc | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [editDocType, setEditDocType] = useState("other");
  const [editTags, setEditTags] = useState("");
  const [editExpiry, setEditExpiry] = useState("");

  const [query, setQuery] = useState("");
  const [searchType, setSearchType] = useState("");
  const [semantic, setSemantic] = useState(false);
  const [searching, setSearching] = useState(false);
  const [searchResult, setSearchResult] = useState<KnowledgeSearchResult | null>(null);

  async function load() {
    try {
      const [list, t, cap] = await Promise.all([
        api.knowledgeDocs(),
        api.knowledgeTypes(),
        api.ocrCapabilities().catch(() => null),
      ]);
      setDocs(list);
      setTypes(t.types);
      if (cap) setOcrCap(cap);
      onCountChange?.(list.length);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  const stats = useMemo(() => {
    const enabled = docs.filter((d) => d.enabled).length;
    const chunks = docs.reduce((sum, d) => sum + d.chunk_count, 0);
    const embedded = docs.reduce((sum, d) => sum + d.embedded_chunks, 0);
    const chars = docs.reduce((sum, d) => sum + d.char_count, 0);
    return { enabled, chunks, embedded, chars };
  }, [docs]);

  const pendingEmbedDocs = useMemo(
    () =>
      docs.filter(
        (d) => d.enabled && d.chunk_count > 0 && d.embedded_chunks < d.chunk_count,
      ),
    [docs],
  );

  function clearFile() {
    setFile(null);
    if (fileRef.current) fileRef.current.value = "";
  }

  async function upload() {
    if (!file || busy) {
      if (!file) setError("请先选择要入库的文件（PDF / DOCX / TXT / MD）");
      return;
    }
    setBusy("upload");
    setError(null);
    setNote(null);
    try {
      const doc = await api.uploadKnowledge(file, {
        title,
        doc_type: docType,
        tags,
        expiry_date: expiryDate,
      });
      setNote(
        doc.chunk_count === 0
          ? `已入库《${doc.title}》：扫描件 PDF，暂无文本，请先手动做 OCR`
          : `已入库《${doc.title}》：已自动切片为 ${doc.chunk_count} 片、${doc.char_count} 字；向量化需手动触发。`,
      );
      setFile(null);
      setTitle("");
      setTags("");
      setExpiryDate("");
      if (fileRef.current) fileRef.current.value = "";
      await load();
      if (semantic) setSemantic(false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function toggle(doc: KnowledgeDoc) {
    setBusy(doc.id);
    setError(null);
    try {
      const next = await api.updateKnowledge(doc.id, { enabled: !doc.enabled });
      setDocs((list) => list.map((d) => (d.id === doc.id ? { ...d, ...next } : d)));
      setNote(`《${doc.title}》已${next.enabled ? "启用" : "停用"}。`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function embed(doc: KnowledgeDoc) {
    setBusy(`embed:${doc.id}`);
    setError(null);
    setNote(null);
    try {
      const res = await api.embedKnowledge(doc.id);
      setNote(`已为《${doc.title}》生成 ${res.embedded} 个切片的向量。`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function embedMissing() {
    if (busy || pendingEmbedDocs.length === 0) return;
    const targets = pendingEmbedDocs;
    const ok = window.confirm(
      `将为 ${targets.length} 份未向量化素材补齐向量索引：\n${targets
        .map((d) => `· ${d.title}`)
        .join("\n")}\n\n切片文本会发送到 AI 服务，确认继续？`,
    );
    if (!ok) return;
    setBusy("embed:all");
    setError(null);
    setNote(null);
    let done = 0;
    let chunks = 0;
    try {
      for (const doc of targets) {
        const res = await api.embedKnowledge(doc.id);
        done += 1;
        chunks += res.embedded;
      }
      setNote(`已为 ${done} 份素材补齐 ${chunks} 个切片的向量。`);
      await load();
    } catch (e) {
      setError(`已处理 ${done}/${targets.length} 份后中断：${(e as Error).message}`);
      await load();
    } finally {
      setBusy(null);
    }
  }

  function openEdit(doc: KnowledgeDoc) {
    setEditing(doc);
    setEditTitle(doc.title);
    setEditDocType(doc.doc_type);
    setEditTags(doc.tags.join("，"));
    setEditExpiry(doc.expiry_date || "");
  }

  async function saveEdit() {
    if (!editing || busy) return;
    setBusy(`edit:${editing.id}`);
    setError(null);
    setNote(null);
    try {
      const next = await api.updateKnowledge(editing.id, {
        title: editTitle,
        doc_type: editDocType,
        tags: editTags
          .split(/[,，、\s]+/)
          .map((t) => t.trim())
          .filter(Boolean),
        expiry_date: editExpiry,
      });
      setDocs((list) => list.map((d) => (d.id === editing.id ? { ...d, ...next } : d)));
      setNote(`已更新《${next.title}》。`);
      setEditing(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function ocrMaterial(doc: KnowledgeDoc) {
    if (busy) return;
    const pending = scannedPagesOf(doc);
    if (!pending.length) return;
    const limit = Math.max(ocrCap?.max_pages ?? 40, 1);
    const dose = pending.slice(0, limit);
    const rest = pending.length - dose.length;
    const host = ocrCap?.egress_host || "第三方 OCR 服务";
    const ok = window.confirm(
      [
        `对《${doc.title}》的 ${dose.length} 页扫描件（${fmtPages(dose)}）做 OCR：页面图片将发送到第三方 ${host}。`,
        "",
        "· 仅发送无文本层的扫描页",
        `· 单次最多 ${limit} 页${rest > 0 ? "，其余下次继续" : ""}`,
        "· 完成后重建切片，已有向量将清空",
        "",
        "确认继续？",
      ].join("\n"),
    );
    if (!ok) return;
    setBusy(doc.id);
    setError(null);
    setNote(null);
    try {
      const next = await api.ocrKnowledge(doc.id);
      const info = next.meta?.ocr as
        | { pages?: number[]; failed?: { page: number }[]; empty?: number[]; skipped?: number }
        | undefined;
      const tail = [
        info?.failed?.length ? `${info.failed.length} 页失败` : "",
        info?.empty?.length ? `${info.empty.length} 页未识别出文字` : "",
        info?.skipped ? `还有 ${info.skipped} 页超出单次上限未识别` : "",
      ]
        .filter(Boolean)
        .join("；");
      setNote(
        `已对《${doc.title}》做 OCR：${next.chunk_count} 个切片、${next.char_count.toLocaleString()} 字${tail ? `；${tail}` : ""}。已有向量已清空。`,
      );
      await load();
      if (detail?.id === doc.id) {
        try {
          setDetail(await api.knowledgeDetail(doc.id));
        } catch {
          /* 详情刷新失败不挡主流程 */
        }
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function remove(doc: KnowledgeDoc) {
    if (!window.confirm(`删除素材《${doc.title}》？该文档的切片和已生成向量会一起删除。`)) return;
    setBusy(doc.id);
    setError(null);
    try {
      await api.deleteKnowledge(doc.id);
      if (detail?.id === doc.id) setDetail(null);
      setNote(`已删除《${doc.title}》。`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function openDetail(doc: KnowledgeDoc) {
    if (detail?.id === doc.id) {
      setDetail(null);
      return;
    }
    setDetailLoading(true);
    setError(null);
    try {
      setDetail(await api.knowledgeDetail(doc.id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDetailLoading(false);
    }
  }

  async function runSearch() {
    const q = query.trim();
    if (!q || searching) {
      if (!q) setError("请输入要检索的关键词或问题");
      return;
    }
    setSearching(true);
    setError(null);
    try {
      const res = await api.searchKnowledge({
        query: q,
        top_k: 6,
        doc_type: searchType,
        semantic,
      });
      setSearchResult(res);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSearching(false);
    }
  }

  return (
    <div className="knowledge-tab">
      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <div className="knowledge-stats">
        <div className="know-stat">
          <span className="know-stat-icon">
            <IconBook width={18} height={18} />
          </span>
          <div>
            <span className="ov-label">素材文档</span>
            <strong>
              {docs.length} <small>份</small>
            </strong>
            <small className="muted">{stats.enabled} 份启用中</small>
          </div>
        </div>
        <div className="know-stat">
          <span className="know-stat-icon">
            <IconDoc width={18} height={18} />
          </span>
          <div>
            <span className="ov-label">可检索切片</span>
            <strong>
              {stats.chunks.toLocaleString()} <small>片</small>
            </strong>
            <small className="muted">{(stats.chars / 10000).toFixed(1)} 万字</small>
          </div>
        </div>
        <div className="know-stat">
          <span className="know-stat-icon">
            <IconSpark width={18} height={18} />
          </span>
          <div>
            <span className="ov-label">向量索引</span>
            <strong>
              {stats.embedded.toLocaleString()} <small>片</small>
            </strong>
            <small className="muted">
              {stats.chunks
                ? `${Math.round((stats.embedded / stats.chunks) * 100)}% 已向量化`
                : "关键词检索随时可用"}
              {pendingEmbedDocs.length > 0 ? ` · ${pendingEmbedDocs.length} 份待补齐` : ""}
            </small>
          </div>
        </div>
        <div className="know-stat">
          <span className="know-stat-icon">
            <IconSpark width={18} height={18} />
          </span>
          <div>
            <span className="ov-label">引用方式</span>
            <strong>写作自动带素材</strong>
            <small className="muted">生成与改写时自动检索</small>
          </div>
        </div>
      </div>

      <section className="panel knowledge-upload">
        <header className="panel-head">
          <div>
            <h2>上传企业素材</h2>
          </div>
        </header>
        <div className="know-upload-grid">
          <div className="profile-field span-2">
            <span>素材文件</span>
            <div className={`know-dropzone ${file ? "has-file" : ""}`}>
              <label className="know-dropzone-main">
                <input
                  ref={fileRef}
                  className="know-file-input"
                  type="file"
                  accept=".pdf,.docx,.txt,.md"
                  onChange={(e) => {
                    const picked = e.target.files?.[0] ?? null;
                    setFile(picked);
                    if (picked && !title) setTitle(picked.name.replace(/\.[^.]+$/, ""));
                  }}
                />
                <span className="know-dropzone-icon">
                  <IconDoc width={19} height={19} />
                </span>
                <span className="know-dropzone-text">
                  <strong>{file ? file.name : "点击选择素材文件"}</strong>
                  <small>
                    {file
                      ? `${(file.size / 1024 / 1024).toFixed(2)} MB · 点击更换文件`
                      : "支持 PDF / DOCX / TXT / MD，单文件不超过 32 MB"}
                  </small>
                </span>
              </label>
              {file && (
                <button type="button" className="ghost mini" onClick={clearFile}>
                  移除
                </button>
              )}
            </div>
          </div>
          <label className="profile-field">
            <span>显示标题</span>
            <input
              value={title}
              maxLength={120}
              placeholder="如：智慧校园解决方案（2026版）"
              onChange={(e) => setTitle(e.target.value)}
            />
            <small>留空时使用文件名</small>
          </label>
          <label className="profile-field">
            <span>素材类型</span>
            <select value={docType} onChange={(e) => setDocType(e.target.value)}>
              {types.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
            <small>用于检索时按类型筛选</small>
          </label>
          <label className="profile-field">
            <span>标签</span>
            <input
              value={tags}
              placeholder="如：教育, 智慧校园, 解决方案"
              onChange={(e) => setTags(e.target.value)}
            />
            <small>逗号或顿号分隔</small>
          </label>
          <label className="profile-field">
            <span>有效期（可选）</span>
            <input
              type="date"
              value={expiryDate}
              onChange={(e) => setExpiryDate(e.target.value)}
            />
            <small>到期后自动不参与检索；留空表示长期有效</small>
          </label>
          <div className="know-upload-action">
            <button className="primary" disabled={busy === "upload" || !file} onClick={() => void upload()}>
              {busy === "upload" ? "解析入库中…" : "上传并解析"}
            </button>
          </div>
        </div>
        <p className="know-upload-tip">
          上传后自动提取文本并切片；切片不会自动向量化，需要时手动点击「向量化」或「一键补齐向量化」（会把切片文本发送到 AI 服务）。
        </p>
      </section>

      <section className="panel">
        <header className="panel-head">
          <div>
            <h2>素材列表</h2>
          </div>
          <div className="know-list-actions">
            <span className="muted small">{loading ? "加载中…" : `共 ${docs.length} 份`}</span>
            {pendingEmbedDocs.length > 0 && (
              <button
                type="button"
                className="ghost small"
                disabled={!!busy}
                title="逐份把缺向量的切片发送到 AI 服务补齐"
                onClick={() => void embedMissing()}
              >
                {busy === "embed:all"
                  ? "补齐中…"
                  : `一键补齐向量化（${pendingEmbedDocs.length} 份）`}
              </button>
            )}
          </div>
        </header>
        {!loading && docs.length === 0 ? (
          <p className="empty">素材库为空，先上传一份素材。</p>
        ) : (
          <div className="table-wrap">
            <table className="table know-table">
              <thead>
                <tr>
                  <th>素材</th>
                  <th style={{ width: 118 }}>类型</th>
                  <th>标签</th>
                  <th style={{ width: 92 }}>切片 / 字数</th>
                  <th style={{ width: 112 }}>有效期</th>
                  <th style={{ width: 82 }}>状态</th>
                  <th style={{ width: 288 }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {docs.map((doc) => {
                  const exp = expiryStatus(doc.expiry_date);
                  const isBusy = busy === doc.id || busy === `embed:${doc.id}`;
                  const allBusy = busy === "embed:all";
                  const embedBusy = busy === `embed:${doc.id}`;
                  const scanned = scannedPagesOf(doc);
                  const ocrPages = ocrPagesOf(doc);
                  const vectorDone = doc.chunk_count > 0 && doc.embedded_chunks >= doc.chunk_count;
                  const vectorPartial = doc.embedded_chunks > 0 && !vectorDone;
                  const vectorLabel =
                    doc.chunk_count === 0
                      ? "待解析切片"
                      : vectorDone
                        ? "已向量化"
                        : vectorPartial
                          ? `向量 ${doc.embedded_chunks}/${doc.chunk_count}`
                          : "未向量化";
                  const vectorCls = vectorDone ? "ok" : vectorPartial ? "warn" : "muted";
                  return (
                    <tr key={doc.id} className={doc.enabled ? "" : "know-disabled"}>
                      <td>
                        <div className="know-title-cell">
                          <strong>{doc.title}</strong>
                          <small className="muted">
                            {doc.filename} · {fmtTime(doc.created_at)}
                          </small>
                        </div>
                      </td>
                      <td>
                        <span className="tag kind">{doc.doc_type_label}</span>
                      </td>
                      <td>
                        <div className="know-tags">
                          {doc.tags.length ? (
                            doc.tags.map((tag) => (
                              <span className="know-tag" key={tag}>
                                {tag}
                              </span>
                            ))
                          ) : (
                            <span className="muted small">—</span>
                          )}
                        </div>
                      </td>
                      <td>
                        <div className="know-chunk-meta">
                          <span>{doc.chunk_count} 片</span>
                          <small className="muted">{doc.char_count.toLocaleString()} 字</small>
                          <span className={`status-chip ${vectorCls} know-vector-chip`}>{vectorLabel}</span>
                          {scanned.length > 0 && (
                            <small
                              className="know-scan-flag"
                              title="这些页没有文本层，无法检索；可点操作列「OCR 识别」补文本"
                            >
                              扫描件 {scanned.length} 页
                            </small>
                          )}
                          {ocrPages.length > 0 && (
                            <small className="know-ocr-flag" title="这些页的文本来自 OCR 识别">
                              OCR {ocrPages.length} 页
                            </small>
                          )}
                        </div>
                      </td>
                      <td>
                        <span className={`status-chip ${exp.cls}`}>{exp.label}</span>
                      </td>
                      <td>
                        <span className={`status-chip ${doc.enabled ? "ok" : "muted"}`}>
                          {doc.enabled ? "启用" : "停用"}
                        </span>
                      </td>
                      <td>
                        <div className="know-actions">
                          <button className="ghost mini" disabled={isBusy || allBusy} onClick={() => void openDetail(doc)}>
                            {detail?.id === doc.id ? "收起切片" : "查看切片"}
                          </button>
                          <button className="ghost mini" disabled={isBusy || allBusy} onClick={() => openEdit(doc)}>
                            编辑
                          </button>
                          <button className="ghost mini" disabled={isBusy || allBusy} onClick={() => void toggle(doc)}>
                            {doc.enabled ? "停用" : "启用"}
                          </button>
                          {scanned.length > 0 && (
                            <button
                              className="ghost mini"
                              disabled={isBusy || allBusy || !ocrCap?.available}
                              title={
                                ocrCap?.available
                                  ? "识别扫描页并重建切片"
                                  : ocrCap?.reason || "OCR 不可用"
                              }
                              onClick={() => void ocrMaterial(doc)}
                            >
                              {isBusy
                                ? "处理中…"
                                : `OCR 识别 ${Math.min(scanned.length, Math.max(ocrCap?.max_pages ?? 40, 1))} 页`}
                            </button>
                          )}
                          <button
                            className="ghost mini"
                            disabled={
                              isBusy ||
                              allBusy ||
                              !doc.enabled ||
                              doc.chunk_count === 0 ||
                              vectorDone
                            }
                            title={
                              doc.chunk_count === 0
                                ? "还没有切片：扫描件先做 OCR 补文本"
                                : vectorDone
                                  ? "所有切片均已生成向量，无需重复点击"
                                  : "生成向量索引（发送切片文本到 AI 服务）"
                            }
                            onClick={() => void embed(doc)}
                          >
                            {embedBusy
                              ? "处理中…"
                              : vectorDone
                                ? "已向量化"
                                : vectorPartial
                                  ? "补齐向量化"
                                  : "向量化"}
                          </button>
                          <button
                            className="ghost mini danger"
                            disabled={isBusy || allBusy}
                            onClick={() => void remove(doc)}
                          >
                            删除
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {detailLoading && <p className="empty">读取切片中…</p>}
        {detail && !detailLoading && (
          <div className="know-detail">
            <div className="know-detail-head">
              <div>
                <strong>{detail.title}</strong>
                <small className="muted">
                  {detail.doc_type_label} · {detail.chunk_count} 个切片 · {detail.char_count.toLocaleString()} 字
                </small>
              </div>
              <button className="ghost small" onClick={() => setDetail(null)}>
                关闭
              </button>
            </div>
            <div className="know-chunk-list">
              {detail.chunks.map((chunk) => (
                <article className="know-chunk" key={chunk.id}>
                  <header>
                    <span className="know-chunk-no">#{chunk.chunk_index + 1}</span>
                    <strong>{chunk.heading || "（无标题段落）"}</strong>
                    {chunk.page && <span className="know-page">第 {chunk.page} 页</span>}
                    <span className="muted small">{chunk.char_count} 字</span>
                    <span className={`status-chip ${chunk.has_embedding ? "ok" : "muted"}`}>
                      {chunk.has_embedding ? "已向量化" : "关键词可检索"}
                    </span>
                  </header>
                  <pre>{chunk.text}</pre>
                </article>
              ))}
            </div>
          </div>
        )}
      </section>

      <section className="panel knowledge-search">
        <header className="panel-head">
          <div>
            <h2>检索测试</h2>
          </div>
        </header>
        <div className="know-search-bar">
          <input
            value={query}
            placeholder="例如：系统架构 数据中台 售后服务响应"
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void runSearch();
            }}
          />
          <select value={searchType} onChange={(e) => setSearchType(e.target.value)}>
            <option value="">全部类型</option>
            {types.map((t) => (
              <option key={t.value} value={t.value}>
                {t.label}
              </option>
            ))}
          </select>
          <label className="know-check">
            <input
              type="checkbox"
              checked={semantic}
              onChange={(e) => setSemantic(e.target.checked)}
            />
            语义检索（bge-m3）
          </label>
          <button className="primary" disabled={searching} onClick={() => void runSearch()}>
            {searching ? "检索中…" : "检索"}
          </button>
        </div>
        {searchResult && (
          <div className="know-search-result">
            <div className="know-search-meta">
              <span className={`status-chip ${searchResult.semantic_used ? "ok" : "muted"}`}>
                {searchResult.semantic_used ? "混合检索（关键词 + 向量）" : "关键词检索"}
              </span>
              <span className="muted small">
                扫描 {searchResult.total_scanned} 个启用切片 · 返回 {searchResult.items.length} 条
              </span>
              {searchResult.semantic_note && (
                <span className="know-search-note">{searchResult.semantic_note}</span>
              )}
            </div>
            {searchResult.items.length === 0 ? (
              <p className="empty">没有命中启用中的素材。换个关键词，或确认相关文档已启用。</p>
            ) : (
              <div className="know-hit-list">
                {searchResult.items.map((item, idx) => (
                  <article className="know-hit" key={item.chunk_id}>
                    <header>
                      <span className="know-hit-no">TOP {idx + 1}</span>
                      <strong>{item.document_title}</strong>
                      <span className="tag kind">{item.doc_type_label}</span>
                      {item.heading && <span className="know-hit-heading">{item.heading}</span>}
                      {item.page && <span className="know-page">第 {item.page} 页</span>}
                      <span className="muted small">
                        综合 {item.score.toFixed(2)}
                        {item.semantic_score > 0 ? ` · 语义 ${item.semantic_score.toFixed(2)}` : ""}
                      </span>
                    </header>
                    <p>{item.snippet}</p>
                  </article>
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {editing && (
        <div
          className="modal-backdrop"
          role="presentation"
          onMouseDown={() => {
            if (!busy) setEditing(null);
          }}
        >
          <div
            className="modal-card know-edit-modal"
            role="dialog"
            aria-modal="true"
            aria-label="编辑素材信息"
            onMouseDown={(e) => e.stopPropagation()}
          >
            <div className="modal-head">
              <div>
                <h2>编辑素材信息</h2>
                <p className="muted small">{editing.filename}</p>
              </div>
              <button className="ghost small" disabled={!!busy} onClick={() => setEditing(null)}>
                关闭
              </button>
            </div>
            <div className="know-edit-grid">
              <label className="profile-field span-2">
                <span>显示标题</span>
                <input
                  value={editTitle}
                  maxLength={120}
                  onChange={(e) => setEditTitle(e.target.value)}
                />
              </label>
              <label className="profile-field">
                <span>素材类型</span>
                <select value={editDocType} onChange={(e) => setEditDocType(e.target.value)}>
                  {types.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="profile-field">
                <span>有效期（可选）</span>
                <input
                  type="date"
                  value={editExpiry}
                  onChange={(e) => setEditExpiry(e.target.value)}
                />
                <small>到期后自动不参与检索；留空表示长期有效</small>
              </label>
              <label className="profile-field span-2">
                <span>标签</span>
                <input
                  value={editTags}
                  placeholder="逗号或顿号分隔"
                  onChange={(e) => setEditTags(e.target.value)}
                />
              </label>
            </div>
            <div className="modal-actions">
              <button className="ghost" disabled={!!busy} onClick={() => setEditing(null)}>
                取消
              </button>
              <button
                className="primary"
                disabled={!!busy || !editTitle.trim()}
                onClick={() => void saveEdit()}
              >
                {busy === `edit:${editing.id}` ? "保存中…" : "保存"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}