import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type KnowledgeDetail,
  type KnowledgeDoc,
  type KnowledgeSearchResult,
  type OcrCapabilities,
} from "../api";
import { IconBook, IconDoc, IconSpark } from "../components/Icons";
import { fmtTime } from "../format";

type DocTypeOption = { value: string; label: string };

function scannedPagesOf(doc: KnowledgeDoc): number[] {
  const raw = doc.meta?.scanned_pages;
  return Array.isArray(raw) ? raw.filter((n): n is number => typeof n === "number") : [];
}

function ocrPagesOf(doc: KnowledgeDoc): number[] {
  const info = doc.meta?.ocr as { pages?: unknown } | undefined;
  return Array.isArray(info?.pages) ? info!.pages.filter((n): n is number => typeof n === "number") : [];
}

function fmtPages(pages: number[], max = 8): string {
  const shown = pages.slice(0, max).join("、");
  return pages.length > max ? `第 ${shown} 等页` : `第 ${shown} 页`;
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
          ? `已入库《${doc.title}》：这是扫描件 PDF，暂无可用文本；点列表里的「OCR 识别」补文本后才会生成切片`
          : `已入库《${doc.title}》：${doc.chunk_count} 个切片，${doc.char_count} 字，可立即用于写作引用。`,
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
      setNote(`《${doc.title}》已${next.enabled ? "启用" : "停用"}${next.enabled ? "" : "，不再参与检索和引用"}。`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function embed(doc: KnowledgeDoc) {
    setBusy(doc.id);
    setError(null);
    setNote(null);
    try {
      const res = await api.embedKnowledge(doc.id);
      setNote(`已为《${doc.title}》生成 ${res.embedded} 个切片的向量索引，可尝试语义检索。`);
      await load();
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
        `把《${doc.title}》的 ${dose.length} 页扫描件（${fmtPages(dose)}）渲染成图片，发送到第三方 ${host} 做 OCR 识别。`,
        "",
        "· 只送没有文本层的页，已有文本的页不会发送",
        `· 单次最多 ${limit} 页${rest > 0 ? "，超出部分本轮不发，之后可再点一次继续" : ""}`,
        "· 识别完会按 OCR 文本 + 原文重建该素材的全部切片；已有向量索引会清空，需重新点「向量化」",
        "· 多页并发识别，约 1~1.5 分钟/页，提交后请等页面返回",
        "· 复杂表格与印章不保证准确",
        "",
        "确认发送？",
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
        `已对《${doc.title}》做 OCR：当前 ${next.chunk_count} 个切片、${next.char_count.toLocaleString()} 字${tail ? `；${tail}` : ""}。已有向量已清空，请按需重新点「向量化」。`,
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
              {stats.chunks ? `${Math.round((stats.embedded / stats.chunks) * 100)}% 已向量化` : "关键词检索随时可用"}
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
            <small className="muted">生成与段落扩写自动检索启用文档</small>
          </div>
        </div>
      </div>

      <section className="panel knowledge-upload">
        <header className="panel-head">
          <div>
            <h2>上传企业素材</h2>
            <p className="muted small">
              把历史标书、技术方案、产品手册、售后承诺、资质与案例整理进来，系统会自动切块并保留标题与页码；扫描件 PDF 也可先入库，再手动点「OCR 识别」（只把无文本层的页发到已配置的第三方 OCR 服务）。
            </p>
          </div>
        </header>
        <div className="know-upload-grid">
          <label className="profile-field span-2">
            <span>素材文件</span>
            <input
              ref={fileRef}
              type="file"
              accept=".pdf,.docx,.txt,.md"
              onChange={(e) => {
                const picked = e.target.files?.[0] ?? null;
                setFile(picked);
                if (picked && !title) setTitle(picked.name.replace(/\.[^.]+$/, ""));
              }}
            />
            <small>支持 PDF / DOCX / TXT / MD，单文件不超过 32 MB</small>
          </label>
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
              value={expiryDate}
              placeholder="2027-12-31"
              onChange={(e) => setExpiryDate(e.target.value)}
            />
            <small>资质证照等有期限素材建议填写</small>
          </label>
          <div className="know-upload-action">
            <button className="primary" disabled={busy === "upload" || !file} onClick={() => void upload()}>
              {busy === "upload" ? "解析入库中…" : "上传并解析"}
            </button>
          </div>
        </div>
      </section>

      <section className="panel">
        <header className="panel-head">
          <div>
            <h2>素材列表</h2>
            <p className="muted small">
              停用后不会参与检索和写作引用，但文档与切片仍保留；删除会连同文件与向量一起清理。
            </p>
          </div>
          <span className="muted small">{loading ? "加载中…" : `共 ${docs.length} 份`}</span>
        </header>
        {!loading && docs.length === 0 ? (
          <p className="empty">素材库还是空的。先上传一份技术方案或历史标书，写作时会自动检索引用。</p>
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
                  <th style={{ width: 250 }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {docs.map((doc) => {
                  const exp = expiryStatus(doc.expiry_date);
                  const isBusy = busy === doc.id;
                  const scanned = scannedPagesOf(doc);
                  const ocrPages = ocrPagesOf(doc);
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
                          {doc.embedded_chunks > 0 && (
                            <small className="know-embedded">
                              向量 {doc.embedded_chunks}/{doc.chunk_count}
                            </small>
                          )}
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
                          <button className="ghost mini" onClick={() => void openDetail(doc)}>
                            {detail?.id === doc.id ? "收起" : "切片"}
                          </button>
                          <button className="ghost mini" disabled={isBusy} onClick={() => void toggle(doc)}>
                            {doc.enabled ? "停用" : "启用"}
                          </button>
                          {scanned.length > 0 && (
                            <button
                              className="ghost mini"
                              disabled={isBusy || !ocrCap?.available}
                              title={
                                ocrCap?.available
                                  ? "只把无文本层的扫描页发到第三方做 OCR，并重建切片"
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
                            disabled={isBusy || !doc.enabled || doc.chunk_count === 0}
                            title={
                              doc.chunk_count === 0
                                ? "还没有切片：扫描件先做 OCR 补文本"
                                : "调用 bge-m3 生成向量索引（会把切片文本发送到已配置的 AI 服务）"
                            }
                            onClick={() => void embed(doc)}
                          >
                            {isBusy ? "处理中…" : "向量化"}
                          </button>
                          <button className="ghost mini danger" disabled={isBusy} onClick={() => void remove(doc)}>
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
            <p className="muted small">
              模拟写作时的素材召回：默认本地关键词匹配，不会把内容发到第三方；勾选语义检索才会调用 bge-m3（需要已配置并允许数据出境）。
            </p>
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
    </div>
  );
}