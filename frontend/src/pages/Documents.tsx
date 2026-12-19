import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type ConsistencyReport, type DocumentPageText, type OcrCapabilities, type TenderDocument } from "../api";
import TenderHeader from "../components/TenderHeader";
import { fmtBytes, fmtTime } from "../format";
import { useTender } from "../useTender";

function fmtPages(pages: number[], max = 8): string {
  const shown = pages.slice(0, max).join("、");
  return pages.length > max ? `第 ${shown} 等页` : `第 ${shown} 页`;
}

const DOC_TYPES = [
  { value: "clarification", label: "澄清 / 更正" },
  { value: "qa", label: "答疑" },
  { value: "attachment", label: "附件 / 图纸说明" },
];

const STATE_TEXT: Record<string, string> = {
  conflict: "与主文件冲突",
  consistent: "一致",
  unverifiable: "无法核验",
};

const STATE_TONE: Record<string, string> = {
  conflict: "bad",
  consistent: "ok",
  unverifiable: "warn",
};

export default function Documents() {
  const { id } = useParams();
  const { tender, reload } = useTender(id);
  const [docs, setDocs] = useState<TenderDocument[]>([]);
  const [report, setReport] = useState<ConsistencyReport | null>(null);
  const [docType, setDocType] = useState("clarification");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [preview, setPreview] = useState<DocumentPageText | null>(null);
  const [previewName, setPreviewName] = useState("");
  const [ocrCap, setOcrCap] = useState<OcrCapabilities | null>(null);
  const [ocrBusyId, setOcrBusyId] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => {
    if (!id) return;
    try {
      const [list, consistency, cap] = await Promise.all([
        api.documents(id),
        api.clarifyConsistency(id),
        api.ocrCapabilities().catch(() => null),
      ]);
      setDocs(list);
      setReport(consistency);
      if (cap) setOcrCap(cap);
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  async function upload(file: File | undefined) {
    if (!file || !id) return;
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      setError("目前只支持 PDF 附件");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const doc = await api.uploadDocument(id, file, docType);
      setNote(
        doc.text_chars > 0
          ? `已加入「${doc.filename}」：${doc.page_count} 页，${doc.text_chars} 字文本`
          : `已加入「${doc.filename}」：${doc.page_count} 页，但没有提取到文本（疑似扫描件）；可点右侧「OCR 识别」补文本后再参与对账`,
      );
      await load();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  async function ocrAttachment(doc: TenderDocument) {
    if (!id || ocrBusyId) return;
    const pending = doc.scanned_pages ?? [];
    if (!pending.length) return;
    const limit = Math.max(ocrCap?.max_pages ?? 40, 1);
    const dose = pending.slice(0, limit);
    const rest = pending.length - dose.length;
    const host = ocrCap?.egress_host || "第三方 OCR 服务";
    const ok = window.confirm(
      [
        `把《${doc.filename}》的 ${dose.length} 页扫描件（${fmtPages(dose)}）渲染成图片，发送到第三方 ${host} 做 OCR 识别。`,
        "",
        "· 只送没有文本层的页，已有文本的页不会发送",
        `· 单次最多 ${limit} 页${rest > 0 ? "，超出部分本轮不发，之后可再点一次继续" : ""}`,
        "· 识别文本写回该附件并标注“来自 OCR”，随后按新文本重算跨文件对账",
        "· 多页并发识别，约 1~1.5 分钟/页，提交后请等页面返回",
        "· 复杂表格与印章不保证准确",
        "",
        "确认发送？",
      ].join("\n"),
    );
    if (!ok) return;
    setOcrBusyId(doc.id);
    setError(null);
    setNote(null);
    try {
      const next = await api.ocrDocument(id, doc.id);
      const info = next.ocr;
      const tail = [
        info?.failed?.length ? `${info.failed.length} 页失败（${fmtPages(info.failed.map((f) => f.page))}）` : "",
        info?.empty?.length ? `${info.empty.length} 页未识别出文字` : "",
        info?.skipped ? `还有 ${info.skipped} 页超出单次上限未识别` : "",
      ]
        .filter(Boolean)
        .join("；");
      setNote(
        `已对「${next.filename}」做 OCR：识别 ${info?.pages.length ?? 0} 页，当前文本 ${next.text_chars.toLocaleString()} 字${tail ? `；${tail}` : ""}。对账已按新文本重算。`,
      );
      await load();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setOcrBusyId(null);
    }
  }

  async function remove(doc: TenderDocument) {
    if (!id) return;
    if (!window.confirm(`删除附件「${doc.filename}」？文件会一并从磁盘移除。`)) return;
    setBusy(true);
    setError(null);
    try {
      await api.removeDocument(id, doc.id);
      await load();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function openPage(doc: TenderDocument, pageNo: number) {
    if (!id) return;
    try {
      setPreviewName(doc.filename);
      setPreview(await api.documentPage(id, doc.id, pageNo));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const summary = report?.summary ?? {};
  const conflicts = report?.items.filter((i) => i.state === "conflict") ?? [];
  const attachments = docs.filter((d) => d.doc_type !== "main");
  const main = docs.find((d) => d.doc_type === "main");

  return (
    <div className="page">
      <TenderHeader tender={tender} active="documents" />

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <section className="panel">
        <header className="panel-head">
          <div>
            <h2>项目附件</h2>
            <small className="muted">
              澄清、更正、答疑文件单独入库并保留页码，用于和主招标文件逐字段对账；默认只做本地解析，只有手动点「OCR 识别」才会把扫描页图片发到第三方。
            </small>
          </div>
          <div className="actions">
            <button className="ghost" onClick={() => void load()} disabled={busy}>
              刷新
            </button>
          </div>
        </header>

        <div className="doc-upload">
          <label>
            附件类型
            <select value={docType} onChange={(e) => setDocType(e.target.value)} disabled={busy}>
              {DOC_TYPES.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </select>
          </label>
          <input
            ref={inputRef}
            type="file"
            accept=".pdf"
            hidden
            onChange={(e) => void upload(e.target.files?.[0])}
          />
          <button
            className="button primary"
            onClick={() => inputRef.current?.click()}
            disabled={busy}
          >
            {busy ? "解析中…" : "选择 PDF 附件"}
          </button>
          <span className="muted small">单个 PDF，60MB 以内；同文件不会重复入库；纯扫描件可入库后手动 OCR</span>
        </div>

        {docs.length === 0 ? (
          <p className="empty">还没有附件。补发澄清或答疑时，把 PDF 传上来即可。</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>文件</th>
                <th>类型</th>
                <th className="num">页数</th>
                <th className="num">文本</th>
                <th>状态</th>
                <th>加入时间</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {docs.map((doc) => (
                <tr key={doc.id}>
                  <td className="file">
                    {doc.doc_type === "main" ? (
                      <Link to={`/tenders/${id}/facts`}>{doc.filename}</Link>
                    ) : (
                      doc.filename
                    )}
                  </td>
                  <td>
                    <span className={`badge ${doc.doc_type === "main" ? "info" : "muted"}`}>
                      {doc.doc_type_label}
                    </span>
                  </td>
                  <td className="num">{doc.page_count || "—"}</td>
                  <td className="num">{doc.text_chars ? `${doc.text_chars.toLocaleString()} 字` : "—"}</td>
                  <td>
                    <span
                      className={`badge ${
                        doc.status === "parsed" ? "ok" : doc.status === "failed" ? "bad" : "warn"
                      }`}
                    >
                      {doc.status === "parsed" ? "已解析" : doc.status === "failed" ? "解析失败" : "待解析"}
                    </span>
                    {(doc.scanned_pages?.length ?? 0) > 0 && (
                      <span
                        className="scan-flag"
                        title="这些页没有文本层，无法直接抽取或对账；可手动 OCR 补文本"
                      >
                        扫描件 {doc.scanned_pages.length} 页
                      </span>
                    )}
                    {(doc.ocr?.pages.length ?? 0) > 0 && (
                      <span
                        className="ocr-flag"
                        title={`来自 OCR 识别 · ${doc.ocr?.model || "OCR"} · ${doc.ocr?.dpi || 0} dpi`}
                      >
                        OCR {doc.ocr!.pages.length} 页
                      </span>
                    )}
                    {doc.size ? <em className="muted small"> · {fmtBytes(doc.size)}</em> : null}
                  </td>
                  <td className="muted">{fmtTime(doc.created_at)}</td>
                  <td className="actions">
                    {doc.page_count > 0 && (
                      <button className="link" onClick={() => void openPage(doc, 1)}>
                        看第 1 页
                      </button>
                    )}
                    {doc.doc_type !== "main" && (doc.scanned_pages?.length ?? 0) > 0 && (
                      <button
                        className="link"
                        onClick={() => void ocrAttachment(doc)}
                        disabled={Boolean(ocrBusyId) || !ocrCap?.available}
                        title={
                          ocrCap?.available
                            ? "只把无文本层的扫描页发到第三方做 OCR"
                            : ocrCap?.reason || "OCR 不可用"
                        }
                      >
                        {ocrBusyId === doc.id
                          ? "识别中…"
                          : `OCR 识别 ${Math.min(doc.scanned_pages.length, Math.max(ocrCap?.max_pages ?? 40, 1))} 页`}
                      </button>
                    )}
                    {doc.doc_type !== "main" && (
                      <button className="link danger" onClick={() => void remove(doc)} disabled={busy}>
                        删除
                      </button>
                    )}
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
            <h2>跨文件一致性</h2>
            <small className="muted">
              用澄清 / 答疑里的字段值对照主文件台账；认不出具体值就标「无法核验」，不算冲突。
            </small>
          </div>
        </header>

        <div className="stat-row">
          <div className="stat">
            <span>冲突</span>
            <strong>{summary.conflict ?? 0}</strong>
            <small>需要按最新文件修改</small>
          </div>
          <div className="stat">
            <span>一致</span>
            <strong>{summary.consistent ?? 0}</strong>
            <small>字段值吻合</small>
          </div>
          <div className="stat">
            <span>无法核验</span>
            <strong>{summary.unverifiable ?? 0}</strong>
            <small>没读到可比对的值</small>
          </div>
          <div className="stat">
            <span>已登记附件</span>
            <strong>{attachments.length}</strong>
            <small>{main ? "主文件已登记" : "主文件未登记"}</small>
          </div>
        </div>

        {!report || report.items.length === 0 ? (
          <p className="empty">
            还没有可对账的条目。上传澄清或答疑后，这里会按截止时间、预算 / 最高限价、保证金、工期、项目编号等字段逐条比对。
          </p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>字段</th>
                <th>主招标文件</th>
                <th>附件</th>
                <th>来源</th>
                <th>结论</th>
                <th>说明</th>
              </tr>
            </thead>
            <tbody>
              {report.items.map((item, index) => (
                <tr key={`${item.fact_key}-${item.document_id}-${index}`}>
                  <td className="file">{item.label}</td>
                  <td>
                    {item.main_value || <span className="muted">未抽取</span>}
                    {item.main_page ? <em className="muted small"> · 第 {item.main_page} 页</em> : null}
                  </td>
                  <td>{item.doc_value || <span className="muted">—</span>}</td>
                  <td className="muted small">
                    {(item.sources?.length
                      ? item.sources
                      : [
                          {
                            document_name: item.document_name,
                            page: item.page,
                            doc_value: item.doc_value,
                          },
                        ]
                    ).map((src, i) => (
                      <div key={`${src.document_name}-${src.page ?? 0}-${i}`}>
                        {src.document_name}
                        {src.page ? ` · 第 ${src.page} 页` : ""}
                        {src.doc_value && src.doc_value !== item.doc_value
                          ? `（${src.doc_value}）`
                          : ""}
                      </div>
                    ))}
                  </td>
                  <td>
                    <span className={`badge ${STATE_TONE[item.state] ?? "muted"}`}>
                      {STATE_TEXT[item.state] ?? item.state}
                    </span>
                  </td>
                  <td className="muted small">{item.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {conflicts.length > 0 && (
          <div className="alert warn doc-conflict-tip">
            有 {conflicts.length} 个字段与主文件不一致：投标前请以最新澄清 / 答疑为准，核对截止时间、报价上限与工期。
          </div>
        )}
      </section>

      {preview && (
        <div className="modal-backdrop" role="presentation" onMouseDown={() => setPreview(null)}>
          <div
            className="modal-card doc-preview"
            role="dialog"
            aria-modal="true"
            aria-label="附件原文"
            onMouseDown={(e) => e.stopPropagation()}
          >
            <div className="modal-head">
              <div>
                <p className="eyebrow">附件原文</p>
                <h3>{previewName}</h3>
              </div>
              <button type="button" className="ghost small" onClick={() => setPreview(null)}>
                关闭
              </button>
            </div>
            <div className="doc-preview-nav">
              <button
                className="ghost small"
                disabled={preview.page_no <= 1}
                onClick={() => {
                  const doc = docs.find((d) => d.id === preview.document_id);
                  if (doc) void openPage(doc, preview.page_no - 1);
                }}
              >
                上一页
              </button>
              <span className="muted small">
                第 {preview.page_no} / {preview.page_count} 页
              </span>
              <button
                className="ghost small"
                disabled={preview.page_no >= preview.page_count}
                onClick={() => {
                  const doc = docs.find((d) => d.id === preview.document_id);
                  if (doc) void openPage(doc, preview.page_no + 1);
                }}
              >
                下一页
              </button>
            </div>
            <pre className="doc-preview-text">{preview.text || "这一页没有文本层，可能是扫描件。"}</pre>
          </div>
        </div>
      )}
    </div>
  );
}