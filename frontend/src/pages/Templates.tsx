import { useEffect, useRef, useState } from "react";
import { api, type BidTemplate, type TemplateMode, type TemplatePreview } from "../api";
import { IconDoc } from "../components/Icons";
import { fmtTime } from "../format";

const MODE_LABEL: Record<TemplateMode, string> = {
  open: "明标",
  dark: "暗标",
  both: "通用",
};

function fmtSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function fontLabel(summary: BidTemplate["summary"], key: string): string {
  const f = summary?.fonts?.[key];
  if (!f) return "未设置";
  const name = f.name || "继承默认";
  const size = f.pt != null ? ` ${f.pt}pt` : "";
  return `${name}${size}`;
}

export default function Templates() {
  const [items, setItems] = useState<BidTemplate[]>([]);
  const [builtin, setBuiltin] = useState<BidTemplate | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [category, setCategory] = useState("");
  const [bidMode, setBidMode] = useState<TemplateMode>("both");
  const [isDefault, setIsDefault] = useState(false);
  const fileRef = useRef<HTMLInputElement | null>(null);

  const [editing, setEditing] = useState<BidTemplate | null>(null);
  const [editName, setEditName] = useState("");
  const [editCategory, setEditCategory] = useState("");
  const [editMode, setEditMode] = useState<TemplateMode>("both");
  const [editDefault, setEditDefault] = useState(false);

  const replaceRef = useRef<HTMLInputElement | null>(null);
  const [replaceTarget, setReplaceTarget] = useState<BidTemplate | null>(null);

  const [previewing, setPreviewing] = useState<BidTemplate | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewData, setPreviewData] = useState<TemplatePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewPage, setPreviewPage] = useState(0);

  async function openPreview(item: BidTemplate) {
    setPreviewing(item);
    setPreviewLoading(true);
    setPreviewError(null);
    setPreviewData(null);
    setPreviewPage(0);
    try {
      const data = await api.previewTemplate(item.id);
      setPreviewData(data);
    } catch (e) {
      setPreviewError((e as Error).message);
    } finally {
      setPreviewLoading(false);
    }
  }

  function closePreview() {
    setPreviewing(null);
    setPreviewLoading(false);
    setPreviewError(null);
    setPreviewData(null);
    setPreviewPage(0);
  }

  async function load() {
    try {
      const res = await api.templates();
      setItems(res.items || []);
      setBuiltin(res.builtin || null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  function pickFile(f: File | null) {
    setFile(f);
    if (f && !name.trim()) setName(f.name.replace(/\.docx$/i, ""));
  }

  async function upload() {
    if (!file) {
      setError("请先选择 .docx 模板文件");
      return;
    }
    setBusy("upload");
    setError(null);
    setNote(null);
    try {
      const entry = await api.createTemplate(file, {
        name,
        category,
        bid_mode: bidMode,
        is_default: isDefault,
      });
      const s = entry.summary;
      setNote(
        `已添加《${entry.name}》：本地解析完成（${s.page} · ${s.sections} 节 · 正文 ${fontLabel(s, "Normal")}）。${
          entry.is_default ? "已设为默认模板。" : ""
        }`,
      );
      setFile(null);
      setName("");
      setCategory("");
      setBidMode("both");
      setIsDefault(false);
      if (fileRef.current) fileRef.current.value = "";
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function toggleDefault(item: BidTemplate) {
    setBusy(`default:${item.id}`);
    setError(null);
    setNote(null);
    try {
      await api.updateTemplate(item.id, { is_default: !item.is_default });
      setNote(item.is_default ? `已取消《${item.name}》的默认设置。` : `已将《${item.name}》设为默认模板。`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  function startEdit(item: BidTemplate) {
    setEditing(item);
    setEditName(item.name);
    setEditCategory(item.category || "");
    setEditMode(item.bid_mode);
    setEditDefault(item.is_default);
  }

  async function saveEdit() {
    if (!editing) return;
    setBusy(`edit:${editing.id}`);
    setError(null);
    setNote(null);
    try {
      await api.updateTemplate(editing.id, {
        name: editName,
        category: editCategory,
        bid_mode: editMode,
        is_default: editDefault,
      });
      setNote(`已更新《${editName}》。`);
      setEditing(null);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  function triggerReplace(item: BidTemplate) {
    setReplaceTarget(item);
    if (replaceRef.current) {
      replaceRef.current.value = "";
      replaceRef.current.click();
    }
  }

  async function replaceFile(files: FileList | null) {
    const target = replaceTarget;
    if (!target || !files || files.length === 0) return;
    setBusy(`replace:${target.id}`);
    setError(null);
    setNote(null);
    try {
      const entry = await api.replaceTemplateFile(target.id, files[0]);
      setNote(`已更换《${entry.name}》的文件并重新解析摘要。`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
      setReplaceTarget(null);
    }
  }

  async function copyItem(item: BidTemplate) {
    setBusy(`copy:${item.id}`);
    setError(null);
    setNote(null);
    try {
      const entry = await api.copyLibraryTemplate(item.id);
      setNote(`已复制为你的模板《${entry.name}》，可自由编辑、更换文件或设为默认。`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function remove(item: BidTemplate) {
    if (!window.confirm(`确定删除模板《${item.name}》？已选它的项目会回退到内置版式。`)) return;
    setBusy(`delete:${item.id}`);
    setError(null);
    setNote(null);
    try {
      await api.deleteLibraryTemplate(item.id);
      setNote(`已删除《${item.name}》。引用它的项目会回退到内置版式。`);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="page tpl-page">
      <div className="page-head">
        <div>
          <h1>模板管理</h1>
          <p className="muted">
            维护公司常用的标书版式模板。导出时按项目选用；暗标项目只会推荐或允许选择暗标/通用模板。
          </p>
        </div>
      </div>

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <section className="panel tpl-upload-panel">
        <header className="panel-head">
          <div>
            <h2>上传样式模板</h2>
            <p className="muted small">
              只继承 docx 的页面、页边距、字体样式与页眉页脚；正文仍由智标生成。文件 ≤ 8 MB、最多 3 节。
            </p>
          </div>
        </header>
        <div className="tpl-upload-grid">
          <div
            className={`know-dropzone tpl-dropzone ${file ? "has-file" : ""}`}
            onClick={() => fileRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const f = e.dataTransfer.files?.[0];
              if (f) pickFile(f);
            }}
          >
            <input
              ref={fileRef}
              className="know-file-input"
              type="file"
              accept=".docx"
              onChange={(e) => pickFile(e.target.files?.[0] || null)}
            />
            <div className="know-dropzone-main">
              <span className="know-dropzone-icon">
                <IconDoc width={20} height={20} />
              </span>
              <span className="know-dropzone-text">
                <strong>{file ? file.name : "选择或拖入 .docx 模板文件"}</strong>
                <small>{file ? `${fmtSize(file.size)} · 点击可更换` : "上传后会在本地解析纸张、边距、字体与页眉页脚摘要"}</small>
              </span>
            </div>
            <button
              type="button"
              className="ghost mini"
              onClick={(e) => {
                e.stopPropagation();
                fileRef.current?.click();
              }}
            >
              {file ? "更换" : "选择文件"}
            </button>
          </div>

          <div className="tpl-upload-fields">
            <label className="profile-field">
              <span>模板名称</span>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="例如：公司标准明标版式"
                maxLength={60}
              />
            </label>
            <div className="tpl-field-row">
              <label className="profile-field">
                <span>分类 / 标签</span>
                <input
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
                  placeholder="例如：公司通用 / 暗标匿名"
                  maxLength={30}
                />
              </label>
              <label className="profile-field">
                <span>适用场景</span>
                <select value={bidMode} onChange={(e) => setBidMode(e.target.value as TemplateMode)}>
                  <option value="open">明标（可含公司身份）</option>
                  <option value="dark">暗标（匿名版式）</option>
                  <option value="both">通用</option>
                </select>
              </label>
            </div>
            <div className="tpl-upload-bottom">
              <label className="check-inline tpl-default-check">
                <input
                  type="checkbox"
                  checked={isDefault}
                  onChange={(e) => setIsDefault(e.target.checked)}
                />
                设为默认模板（上传招标文件后自动推荐）
              </label>
              <button className="button primary" disabled={busy === "upload"} onClick={() => void upload()}>
                {busy === "upload" ? "解析中…" : "上传并解析模板"}
              </button>
            </div>
          </div>
        </div>
      </section>

      <section className="panel tpl-list-panel">
        <header className="panel-head">
          <div>
            <h2>自定义模板（{items.length}）</h2>
            <p className="muted small">
              解析摘要完全在本地完成，不调用外部 AI、不上传模板内容；自定义模板对所有用户公开可选，只有创建者或管理员能修改/删除，他人的模板可复制为我的模板后再改。暗标模板请确认页眉页脚不含公司名或 Logo。
            </p>
          </div>
        </header>

        {loading ? (
          <p className="muted small">正在读取模板库…</p>
        ) : items.length === 0 ? (
          <div className="tpl-empty">
            <IconDoc width={30} height={30} />
            <strong>模板库还是空的</strong>
            <span className="muted small">
              先上传一份公司标准版式，或一份去掉公司标识的暗标版式；项目导出默认会使用内置版式。
            </span>
          </div>
        ) : (
          <div className="tpl-grid">
            {items.map((item) => {
              const s = item.summary;
              const identityWarn =
                item.bid_mode === "dark" &&
                (s?.identity_hints || []).some((h) => !h.includes("未在页眉页脚"));
              return (
                <article key={item.id} className="tpl-card">
                  <div className="tpl-card-head">
                    <div className="tpl-card-title">
                      <strong>{item.name}</strong>
                      <div className="tpl-badges">
                        <span className={`tpl-badge mode-${item.bid_mode}`}>{MODE_LABEL[item.bid_mode]}</span>
                        {item.is_default && <span className="tpl-badge default">默认</span>}
                        {item.category && <span className="tpl-badge subtle">{item.category}</span>}
                        <span className={`tpl-badge owner-badge${item.can_edit ? " mine" : ""}`}>
                          {item.can_edit ? "我的模板" : `只读 · ${item.owner_name || "他人"}`}
                        </span>
                      </div>
                    </div>
                    <span className="muted small">{fmtSize(item.size)}</span>
                  </div>

                  <div className="tpl-meta-line muted small">
                    <span className="mono">{item.filename}</span>
                    <span>更新于 {fmtTime(item.updated_at)}</span>
                    {item.owner_name ? <span>归属：{item.owner_name}</span> : null}
                  </div>

                  <dl className="tpl-spec-grid">
                    <div>
                      <dt>纸张</dt>
                      <dd>
                        {s?.page || "—"} · {s?.sections ?? "—"} 节
                      </dd>
                    </div>
                    <div>
                      <dt>页边距</dt>
                      <dd>
                        上 {s?.margins?.top ?? "—"} / 下 {s?.margins?.bottom ?? "—"} / 左{" "}
                        {s?.margins?.left ?? "—"} / 右 {s?.margins?.right ?? "—"} cm
                      </dd>
                    </div>
                    <div>
                      <dt>正文 / 标题</dt>
                      <dd>
                        {fontLabel(s, "Normal")} · H1 {fontLabel(s, "Heading 1")}
                      </dd>
                    </div>
                    <div>
                      <dt>页眉 / 页脚</dt>
                      <dd>
                        {s?.header_text ? `页眉「${s.header_text}」` : "无页眉文字"}
                        {s?.footer_text ? ` · 页脚「${s.footer_text}」` : ""}
                      </dd>
                    </div>
                  </dl>

                  <div className="tpl-hints">
                    {(s?.identity_hints || []).map((h) => (
                      <span key={h} className={h.includes("未在页眉页脚") ? "tpl-hint ok" : "tpl-hint warn"}>
                        {h}
                      </span>
                    ))}
                    {s?.has_header_footer_image ? <span className="tpl-hint warn">页眉页脚含图片/Logo</span> : null}
                  </div>

                  {identityWarn && (
                    <p className="tpl-dark-warn">
                      当前标为「暗标」，但摘要检测到公司名称或图片/Logo 特征，导出前请再确认匿名要求。
                    </p>
                  )}

                  <div className="tpl-card-actions">
                    <button
                      type="button"
                      className="button ghost small tpl-preview-btn"
                      onClick={() => void openPreview(item)}
                    >
                      样例预览
                    </button>
                    <button
                      type="button"
                      className="button ghost small"
                      disabled={!!busy}
                      onClick={() => void copyItem(item)}
                    >
                      {item.can_edit ? "复制一份" : "复制为我的模板"}
                    </button>
                    {item.can_edit && (
                      <>
                        <button
                          type="button"
                          className="button ghost small"
                          disabled={!!busy}
                          onClick={() => void toggleDefault(item)}
                        >
                          {item.is_default ? "取消默认" : "设为默认"}
                        </button>
                        <button
                          type="button"
                          className="button ghost small"
                          disabled={!!busy}
                          onClick={() => startEdit(item)}
                        >
                          编辑
                        </button>
                        <button
                          type="button"
                          className="button ghost small"
                          disabled={!!busy}
                          onClick={() => triggerReplace(item)}
                        >
                          更换文件
                        </button>
                        <button
                          type="button"
                          className="button ghost small danger-text"
                          disabled={!!busy}
                          onClick={() => void remove(item)}
                        >
                          删除
                        </button>
                      </>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}

        <input
          ref={replaceRef}
          type="file"
          accept=".docx"
          hidden
          onChange={(e) => void replaceFile(e.target.files)}
        />
      </section>

      <section className="panel tpl-builtin-panel">
        <header className="panel-head">
          <div>
            <h2>系统内置版式</h2>
            <p className="muted small">
              系统兜底版式，不参与默认模板推荐；没有公司名和 Logo，明标、暗标都可以使用。
            </p>
          </div>
          <span className="tpl-badge subtle">系统内置 · 只读</span>
        </header>
        {builtin ? (
          <article className="tpl-card tpl-card-builtin">
            <div className="tpl-card-head">
              <div className="tpl-card-title">
                <strong>{builtin.name}</strong>
                <div className="tpl-badges">
                  <span className="tpl-badge mode-both">通用</span>
                  <span className="tpl-badge subtle">不可编辑 / 删除</span>
                </div>
              </div>
              <span className="muted small">只读</span>
            </div>

            <dl className="tpl-spec-grid">
              <div>
                <dt>纸张</dt>
                <dd>
                  {builtin.summary?.page || "A4"} · {builtin.summary?.sections ?? 2} 节（封面独立）
                </dd>
              </div>
              <div>
                <dt>页边距</dt>
                <dd>
                  上 {builtin.summary?.margins?.top ?? 2.54} / 下 {builtin.summary?.margins?.bottom ?? 2.54} /
                  左 {builtin.summary?.margins?.left ?? 3.0} / 右 {builtin.summary?.margins?.right ?? 2.6} cm
                </dd>
              </div>
              <div>
                <dt>正文 / 标题</dt>
                <dd>
                  正文 {fontLabel(builtin.summary, "Normal")} · H1 {fontLabel(builtin.summary, "Heading 1")} · H2{" "}
                  {fontLabel(builtin.summary, "Heading 2")}
                </dd>
              </div>
              <div>
                <dt>页眉 / 页脚</dt>
                <dd>
                  页眉「{builtin.summary?.header_text || "项目名称 + 投标文件"}」 · 页脚「
                  {builtin.summary?.footer_text || "第 X 页 共 Y 页"}」
                </dd>
              </div>
            </dl>

            <ul className="tpl-builtin-notes">
              {(builtin.notes || []).map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>

            <div className="tpl-hints">
              {(builtin.summary?.identity_hints || []).map((h) => (
                <span key={h} className="tpl-hint ok">
                  {h}
                </span>
              ))}
            </div>
            <div className="tpl-card-actions">
              <button type="button" className="button ghost small" onClick={() => void openPreview(builtin)}>
                样例预览
              </button>
            </div>
            <p className="tpl-readonly-foot">系统兜底 · 不可编辑、不可删除、不可设为默认；导出页仍可选择「内置版式」。</p>
          </article>
        ) : (
          <p className="muted small">正在读取内置版式摘要…</p>
        )}
      </section>

      {previewing && (
        <div className="modal-backdrop tpl-preview-backdrop" onClick={() => !previewLoading && closePreview()}>
          <div className="modal-card tpl-preview-modal" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div>
                <p className="eyebrow">样例预览</p>
                <h3>{previewing.name}</h3>
                <p className="muted small tpl-preview-sub">
                  使用真实导出流程套用该模板生成的小样，用于查看版式效果；正文为示例内容，不会写入任何项目。
                </p>
              </div>
              <button className="ghost small" onClick={closePreview}>
                关闭
              </button>
            </div>

            {previewLoading ? (
              <div className="tpl-preview-loading">
                <span className="tpl-preview-spinner" />
                <strong>正在生成本地样例预览…</strong>
                <span className="muted small">首次或渲染器冷启动可能需要几十秒到一两分钟；生成后会缓存，下一次秒开。</span>
              </div>
            ) : previewError ? (
              <div className="alert bad">{previewError}</div>
            ) : previewData ? (
              <div className="tpl-preview-body">
                <div className="tpl-preview-toolbar">
                  <div className="tpl-preview-nav">
                    <button
                      className="button ghost small"
                      disabled={previewPage <= 0}
                      onClick={() => setPreviewPage((p) => Math.max(0, p - 1))}
                    >
                      上一页
                    </button>
                    <span className="tpl-preview-page">
                      第 {previewPage + 1} / {previewData.pages.length} 页
                      {previewData.truncated ? `（共 ${previewData.page_count} 页，仅展示前 ${previewData.shown_pages} 页）` : ""}
                    </span>
                    <button
                      className="button ghost small"
                      disabled={previewPage >= previewData.pages.length - 1}
                      onClick={() => setPreviewPage((p) => Math.min(previewData.pages.length - 1, p + 1))}
                    >
                      下一页
                    </button>
                  </div>
                  <span className="muted small">
                    {previewData.cached ? "缓存命中" : "刚刚生成"} · 渲染器：{previewData.renderer || "本地"}
                  </span>
                </div>
                {previewData.pages.length > 1 ? (
                  <div className="tpl-preview-thumbs">
                    {previewData.pages.map((p, idx) => (
                      <button
                        key={p.page}
                        className={`tpl-preview-thumb ${idx === previewPage ? "active" : ""}`}
                        onClick={() => setPreviewPage(idx)}
                        title={`第 ${p.page} 页`}
                      >
                        {p.page}
                      </button>
                    ))}
                  </div>
                ) : null}
                <div className="tpl-preview-stage">
                  {previewData.pages[previewPage] ? (
                    <img
                      src={previewData.pages[previewPage].image}
                      alt={`${previewing.name} 第 ${previewPage + 1} 页样例预览`}
                    />
                  ) : (
                    <span className="muted small">没有可显示的预览页</span>
                  )}
                </div>
              </div>
            ) : null}
          </div>
        </div>
      )}

      {editing && (
        <div className="modal-backdrop" onClick={() => setEditing(null)}>
          <div className="modal-card" onClick={(e) => e.stopPropagation()}>
            <div className="modal-head">
              <div>
                <p className="eyebrow">模板设置</p>
                <h3>{editing.name}</h3>
              </div>
              <button className="ghost small" onClick={() => setEditing(null)}>
                关闭
              </button>
            </div>
            <div className="users-edit-form">
              <label className="profile-field">
                <span>模板名称</span>
                <input value={editName} onChange={(e) => setEditName(e.target.value)} maxLength={60} />
              </label>
              <label className="profile-field">
                <span>分类 / 标签</span>
                <input
                  value={editCategory}
                  onChange={(e) => setEditCategory(e.target.value)}
                  maxLength={30}
                />
              </label>
              <label className="profile-field">
                <span>适用场景</span>
                <select value={editMode} onChange={(e) => setEditMode(e.target.value as TemplateMode)}>
                  <option value="open">明标（可含公司身份）</option>
                  <option value="dark">暗标（匿名版式）</option>
                  <option value="both">通用</option>
                </select>
              </label>
              <label className="users-checkbox">
                <input
                  type="checkbox"
                  checked={editDefault}
                  onChange={(e) => setEditDefault(e.target.checked)}
                />
                设为默认模板
              </label>
            </div>
            <div className="modal-actions">
              <button className="button ghost" onClick={() => setEditing(null)}>
                取消
              </button>
              <button
                className="button primary"
                disabled={busy === `edit:${editing.id}`}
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