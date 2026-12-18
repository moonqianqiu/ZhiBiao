import { useState } from "react";
import { api, type PageContent } from "../api";

function highlight(text: string, quote?: string | null) {
  const q = (quote || "").trim();
  if (!q || !text) return text;
  let needle = q;
  let idx = text.indexOf(needle);
  if (idx < 0 && q.length > 14) {
    needle = q.slice(0, 14);
    idx = text.indexOf(needle);
  }
  if (idx < 0) return text;
  return (
    <>
      {text.slice(0, idx)}
      <mark>{text.slice(idx, idx + needle.length)}</mark>
      {text.slice(idx + needle.length)}
    </>
  );
}

export default function SourcePageLink({
  tenderId,
  page,
  quote,
  label,
}: {
  tenderId: string;
  page: number | null | undefined;
  quote?: string | null;
  label?: string;
}) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<PageContent | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!page) return <span className="muted">—</span>;

  async function show() {
    if (!page) return;
    setOpen(true);
    setError(null);
    if (data?.page_no === page) return;
    setLoading(true);
    try {
      setData(await api.page(tenderId, page));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <button type="button" className="page-link" onClick={() => void show()} title="查看原文摘录并跳 PDF 页">
        {label ? `${label} ` : ""}第 {page} 页
      </button>
      {open && (
        <div className="source-modal-backdrop" onClick={() => setOpen(false)}>
          <div className="source-modal" onClick={(e) => e.stopPropagation()}>
            <header className="source-modal-head">
              <div>
                <strong>招标原文 · 第 {page} 页</strong>
                <span className="muted small"> 高亮为规则 / 台账引用的原文片段</span>
              </div>
              <button className="ghost small" onClick={() => setOpen(false)}>
                关闭
              </button>
            </header>
            {loading && <p className="empty">正在读取原文…</p>}
            {error && <div className="alert bad">{error}</div>}
            {data && (
              <div className="source-page-text">{highlight(data.text || "（这一页没有可提取的文本）", quote)}</div>
            )}
            <footer className="source-modal-foot">
              <a
                className="button primary"
                href={api.pdfUrl(tenderId, page)}
                target="_blank"
                rel="noreferrer"
              >
                打开原文 PDF 第 {page} 页
              </a>
              <span className="muted small">新标签打开原件，并自动跳到页码</span>
            </footer>
          </div>
        </div>
      )}
    </>
  );
}