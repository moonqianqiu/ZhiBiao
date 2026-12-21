import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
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

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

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
      {open &&
        createPortal(
          <div className="source-modal-backdrop" onClick={() => setOpen(false)}>
            <div
              className="source-modal"
              role="dialog"
              aria-modal="true"
              aria-label={`招标原文第 ${page} 页`}
              onClick={(e) => e.stopPropagation()}
            >
              <header className="source-modal-head">
                <div>
                  <p className="eyebrow">招标原文摘录</p>
                  <strong>第 {page} 页</strong>
                </div>
                <button type="button" className="ghost small" onClick={() => setOpen(false)}>
                  关闭
                </button>
              </header>
              <div className="source-modal-body">
                {loading && <p className="empty">正在读取原文…</p>}
                {error && <div className="alert bad">{error}</div>}
                {data && (
                  <div className="source-page-text">{highlight(data.text || "（这一页没有可提取的文本）", quote)}</div>
                )}
              </div>
              <footer className="source-modal-foot">
                <span className="muted small">按 Esc 或点击空白处关闭；可在新窗口打开 PDF 查看原版式</span>
                <a
                  className="button primary"
                  href={api.pdfUrl(tenderId, page)}
                  target="_blank"
                  rel="noreferrer"
                >
                  打开原文 PDF 第 {page} 页
                </a>
              </footer>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}