import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, type Placeholder } from "../api";
import { slotKey } from "../format";
import { IconCalendar, IconCheck, IconEdit, IconStamp, IconText } from "./Icons";

interface Props {
  tenderId: string;
  todos: Placeholder[];
  total: number;
  onRefresh: () => Promise<void>;
  onNote: (msg: string | null) => void;
}

type KindFilter = "all" | "date" | "sign" | "text";

const KIND_META: Record<string, { label: string; icon: ReactNode; cls: string }> = {
  date: { label: "日期", icon: <IconCalendar width={14} height={14} />, cls: "date" },
  sign: { label: "签字 / 盖章", icon: <IconStamp width={14} height={14} />, cls: "sign" },
  text: { label: "文本", icon: <IconText width={14} height={14} />, cls: "text" },
};

function kindOf(t: Placeholder) {
  return KIND_META[t.kind] ? t.kind : "text";
}

function todayISO() {
  const d = new Date();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${mm}-${dd}`;
}

function chineseDate(iso: string) {
  const [y, m, d] = iso.split("-").map(Number);
  if (!y || !m || !d) return "";
  return `${y}年${m}月${d}日`;
}

function fileSize(bytes: number) {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function renderContext(t: Placeholder): ReactNode[] {
  const text = t.context || t.snippet;
  const nodes: ReactNode[] = [];
  let from = 0;
  let seen = 0;
  let key = 0;
  while (true) {
    const pos = text.indexOf(t.pattern, from);
    if (pos < 0) break;
    if (pos > from) nodes.push(<span key={key++}>{text.slice(from, pos)}</span>);
    const active = seen === t.occurrence;
    nodes.push(
      <mark key={key++} className={`ph-mark${active ? " active" : ""}`}>
        {t.pattern}
      </mark>,
    );
    from = pos + t.pattern.length;
    seen += 1;
  }
  if (from < text.length) nodes.push(<span key={key++}>{text.slice(from)}</span>);
  if (nodes.length === 0) nodes.push(<span key="raw">{text}</span>);
  return nodes;
}

export default function PlaceholderWorkbench({ tenderId, todos, total, onRefresh, onNote }: Props) {
  const [filter, setFilter] = useState<KindFilter>("all");
  const [keyword, setKeyword] = useState("");
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [dateValue, setDateValue] = useState(todayISO());
  const [signMode, setSignMode] = useState<"image" | "text">("image");
  const [signFile, setSignFile] = useState<File | null>(null);
  const [signPreview, setSignPreview] = useState<string | null>(null);
  const [signDragging, setSignDragging] = useState(false);
  const signInputRef = useRef<HTMLInputElement | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filledCount, setFilledCount] = useState(0);
  const pendingNext = useRef<string | null>(null);

  const counts = useMemo(() => {
    const c = { all: todos.length, date: 0, sign: 0, text: 0 };
    for (const t of todos) c[kindOf(t) as "date" | "sign" | "text"] += 1;
    return c;
  }, [todos]);

  const chapterCount = useMemo(() => new Set(todos.map((t) => t.section_id)).size, [todos]);

  const filtered = useMemo(() => {
    const kw = keyword.trim();
    return todos.filter((t) => {
      if (filter !== "all" && kindOf(t) !== filter) return false;
      if (!kw) return true;
      return (
        t.title.includes(kw) ||
        t.snippet.includes(kw) ||
        t.context.includes(kw) ||
        t.location.includes(kw)
      );
    });
  }, [todos, filter, keyword]);

  const groups = useMemo(() => {
    const map = new Map<number, { sectionId: number; seq: number; title: string; items: Placeholder[] }>();
    for (const t of filtered) {
      const group = map.get(t.section_id);
      if (group) group.items.push(t);
      else map.set(t.section_id, { sectionId: t.section_id, seq: t.seq, title: t.title, items: [t] });
    }
    return Array.from(map.values());
  }, [filtered]);

  // 选中的项被填掉/筛掉后，自动落到下一条
  useEffect(() => {
    if (todos.length === 0) {
      setSelectedKey(null);
      return;
    }
    const keys = new Set(todos.map(slotKey));
    if (selectedKey && keys.has(selectedKey) && filtered.some((t) => slotKey(t) === selectedKey)) {
      return;
    }
    if (pendingNext.current && keys.has(pendingNext.current)) {
      const next = pendingNext.current;
      pendingNext.current = null;
      setSelectedKey(next);
      return;
    }
    const first = filtered[0] ?? todos[0];
    if (first) setSelectedKey(slotKey(first));
  }, [todos, filtered, selectedKey]);

  const selected =
    todos.find((t) => slotKey(t) === selectedKey) ?? filtered[0] ?? todos[0] ?? null;
  const selectedId = selected ? slotKey(selected) : "";

  useEffect(() => {
    setDraft("");
    setDateValue(todayISO());
    setSignMode("image");
    setSignFile(null);
    setSignPreview(null);
    setSignDragging(false);
    setError(null);
  }, [selectedId]);

  useEffect(() => {
    if (!signFile) {
      setSignPreview(null);
      return;
    }
    const url = URL.createObjectURL(signFile);
    setSignPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [signFile]);

  function pickSignFile(file: File | null | undefined) {
    if (!file) return;
    const typeOk =
      file.type === "image/png" ||
      file.type === "image/jpeg" ||
      /\.(png|jpe?g)$/i.test(file.name);
    if (!typeOk) {
      setError("仅支持 PNG 或 JPG 图片");
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setError("图片不能超过 5MB");
      return;
    }
    setError(null);
    setSignFile(file);
  }

  async function save(t: Placeholder) {
    if (saving) return;
    const isDate = kindOf(t) === "date";
    const isImageSign = kindOf(t) === "sign" && signMode === "image";
    if (isImageSign && !signFile) {
      setError("请先选择签章图片，或切换到「填写文字」");
      return;
    }
    let value = isDate ? chineseDate(dateValue) : isImageSign ? "" : draft.trim();
    if (!value && !isImageSign) {
      setError(isDate ? "请先选择日期" : "请先输入内容");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      if (isImageSign && signFile) {
        const uploaded = await api.uploadFillImage(tenderId, signFile);
        value = uploaded.marker;
      }
      await api.fillPlaceholder(tenderId, {
        section_id: t.section_id,
        version: t.version,
        block_index: t.block_index,
        pattern: t.pattern,
        value,
        row: t.row,
        col: t.col,
        occurrence: t.occurrence,
        offset: t.offset,
      });
      const index = todos.findIndex((x) => slotKey(x) === slotKey(t));
      const next = todos[index + 1] ?? todos[index - 1] ?? null;
      pendingNext.current = next && slotKey(next) !== slotKey(t) ? slotKey(next) : null;
      await onRefresh();
      setDraft("");
      setDateValue(todayISO());
      setSignFile(null);
      setFilledCount((n) => n + 1);
      onNote(
        isImageSign
          ? "已填入签章图片，导出时会嵌入对应位置，检查已重算。"
          : `已填入「${value.length > 24 ? `${value.slice(0, 24)}…` : value}」，检查已重算。`,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  if (todos.length === 0) {
    return (
      <div className="ph-empty">
        <span className="ph-empty-icon">
          <IconCheck width={26} height={26} />
        </span>
        <div>
          <strong>待填清单已清空</strong>
          <p className="muted small">没有扫描到占位符。</p>
        </div>
      </div>
    );
  }

  const totalPositions = Math.max(total, todos.length);
  const selectedKind = selected ? kindOf(selected) : "text";
  const meta = KIND_META[selectedKind];
  const sameCount = selected
    ? (selected.context || "").split(selected.pattern).length - 1
    : 0;

  return (
    <div className="ph-workbench-wrap">
      <div className="ph-summary">
        <div className="ph-summary-card">
          <span>待填空位</span>
          <strong>{todos.length}</strong>
          <small>共 {totalPositions} 处占位文本</small>
        </div>
        <div className="ph-summary-card">
          <span>涉及章节</span>
          <strong>{chapterCount}</strong>
          <small>按章节分组逐条处理</small>
        </div>
        <div className="ph-summary-card kind-card date">
          <span>
            <IconCalendar width={14} height={14} /> 日期
          </span>
          <strong>{counts.date}</strong>
          <small>结构化日期选择</small>
        </div>
        <div className="ph-summary-card kind-card sign">
          <span>
            <IconStamp width={14} height={14} /> 签字盖章
          </span>
          <strong>{counts.sign}</strong>
          <small>可传签章图片或填文字</small>
        </div>
        <div className="ph-summary-card kind-card text">
          <span>
            <IconText width={14} height={14} /> 文本
          </span>
          <strong>{counts.text}</strong>
          <small>支持多行拆段</small>
        </div>
        <div className={`ph-summary-card done ${filledCount > 0 ? "has" : ""}`}>
          <span>本次已填</span>
          <strong>{filledCount}</strong>
          <small>{filledCount > 0 ? "检查已实时重算" : "点右侧填入开始"}</small>
        </div>
      </div>

      <div className="ph-toolbar">
        <div className="segmented">
          {(
            [
              ["all", "全部", counts.all],
              ["date", "日期", counts.date],
              ["sign", "签字盖章", counts.sign],
              ["text", "文本", counts.text],
            ] as [KindFilter, string, number][]
          ).map(([key, label, n]) => (
            <button key={key} className={filter === key ? "on" : ""} onClick={() => setFilter(key)}>
              {label} <span>{n}</span>
            </button>
          ))}
        </div>
        <input
          className="search"
          placeholder="搜章节 / 片段 / 上下文"
          value={keyword}
          onChange={(e) => setKeyword(e.target.value)}
        />
      </div>

      <div className="ph-workbench">
        <aside className="ph-list" aria-label="待填项列表">
          {groups.length === 0 ? (
            <p className="empty">当前筛选下没有待填项。</p>
          ) : (
            groups.map((g) => (
              <div key={g.sectionId} className="ph-group">
                <div className="ph-group-head" title={g.title}>
                  <span className="ph-seq">第 {g.seq} 章</span>
                  <span className="ph-group-title">{g.title}</span>
                  <em>{g.items.length}</em>
                </div>
                {g.items.map((t) => {
                  const active = selected && slotKey(t) === slotKey(selected);
                  const m = KIND_META[kindOf(t)];
                  return (
                    <button
                      key={slotKey(t)}
                      className={`ph-item${active ? " active" : ""}`}
                      onClick={() => setSelectedKey(slotKey(t))}
                    >
                      <span className={`ph-kind ${m.cls}`}>
                        {m.icon}
                        {m.label}
                      </span>
                      <span className="ph-snippet">{t.snippet}</span>
                      <span className="ph-loc">{t.location}</span>
                    </button>
                  );
                })}
              </div>
            ))
          )}
        </aside>

        <div className="ph-detail">
          {selected ? (
            <>
              <div className="ph-detail-head">
                <div className="ph-detail-meta">
                  <span className="ph-chapter">
                    第 {selected.seq} 章《{selected.title}》
                  </span>
                  <span className="ph-loc-chip">{selected.location}</span>
                  <span className={`ph-kind ${meta.cls}`}>
                    {meta.icon}
                    {meta.label}
                  </span>
                </div>
                <Link
                  className="ghost mini button-link"
                  to={`/tenders/${tenderId}/outline?section=${selected.section_id}`}
                >
                  <IconEdit width={13} height={13} /> 编辑整章
                </Link>
              </div>

              <div className="ph-context-label">原文上下文</div>
              <div className="ph-context">{renderContext(selected)}</div>

              <div className="ph-form">
                {selectedKind === "date" ? (
                  <label className="ph-form-label">
                    <span>选择日期</span>
                    <div className="ph-date-row">
                      <input
                        type="date"
                        value={dateValue}
                        onChange={(e) => setDateValue(e.target.value)}
                        autoFocus
                      />
                      <span className="ph-date-preview">
                        将替换「{selected.pattern}」为 <strong>{chineseDate(dateValue) || "—"}</strong>
                      </span>
                    </div>
                  </label>
                ) : selectedKind === "sign" ? (
                  <div className="ph-form-label">
                    <span>填入签字 / 盖章</span>
                    <div className="ph-sign-mode" role="tablist" aria-label="签章填入方式">
                      <button
                        type="button"
                        role="tab"
                        aria-selected={signMode === "image"}
                        className={signMode === "image" ? "on" : ""}
                        onClick={() => {
                          setSignMode("image");
                          setError(null);
                        }}
                      >
                        上传签章图片
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={signMode === "text"}
                        className={signMode === "text" ? "on" : ""}
                        onClick={() => {
                          setSignMode("text");
                          setError(null);
                        }}
                      >
                        填写文字
                      </button>
                    </div>
                    {signMode === "image" ? (
                      <>
                        <input
                          ref={signInputRef}
                          type="file"
                          accept="image/png,image/jpeg"
                          hidden
                          onChange={(e) => {
                            pickSignFile(e.target.files?.[0]);
                            e.target.value = "";
                          }}
                        />
                        {signFile && signPreview ? (
                          <div className="ph-sign-preview-card">
                            <div className="ph-sign-preview">
                              <img src={signPreview} alt="签章图片预览" />
                            </div>
                            <div className="ph-sign-file">
                              <strong title={signFile.name}>{signFile.name}</strong>
                              <small>{fileSize(signFile.size)} · 保存后导出时会嵌入对应位置</small>
                              <div className="ph-sign-actions">
                                <button
                                  type="button"
                                  className="ghost mini"
                                  onClick={() => signInputRef.current?.click()}
                                >
                                  更换图片
                                </button>
                                <button
                                  type="button"
                                  className="ghost mini danger"
                                  onClick={() => {
                                    setSignFile(null);
                                    setError(null);
                                  }}
                                >
                                  移除
                                </button>
                              </div>
                            </div>
                          </div>
                        ) : (
                          <button
                            type="button"
                            className={`ph-sign-upload${signDragging ? " dragging" : ""}`}
                            onClick={() => signInputRef.current?.click()}
                            onDragOver={(e) => {
                              e.preventDefault();
                              setSignDragging(true);
                            }}
                            onDragLeave={() => setSignDragging(false)}
                            onDrop={(e) => {
                              e.preventDefault();
                              setSignDragging(false);
                              pickSignFile(e.dataTransfer.files?.[0]);
                            }}
                          >
                            <span className="ph-sign-upload-icon" aria-hidden="true">
                              ＋
                            </span>
                            <span className="ph-sign-upload-copy">
                              <strong>点击上传或拖入签章图片</strong>
                              <small>支持透明底 PNG / JPG，单个不超过 5MB</small>
                            </span>
                          </button>
                        )}
                        <small className="muted">
                          导出时按约 2cm 高嵌入文档；没有合适图片也可以切到「填写文字」。
                        </small>
                      </>
                    ) : (
                      <>
                        <textarea
                          rows={2}
                          value={draft}
                          maxLength={2000}
                          placeholder="如：张三 / 北京示例环境科技有限公司"
                          onChange={(e) => setDraft(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void save(selected);
                          }}
                        />
                        <small className="muted">
                          仅填入印刷体文字，仍需手签或盖章；也可切到「上传签章图片」。
                        </small>
                      </>
                    )}
                  </div>
                ) : (
                  <label className="ph-form-label">
                    <span>填入内容</span>
                    <textarea
                      rows={4}
                      value={draft}
                      maxLength={2000}
                      autoFocus
                      placeholder="输入正文；换行会拆成多个段落"
                      onChange={(e) => setDraft(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void save(selected);
                      }}
                    />
                    <small className="muted">支持多行；Ctrl + Enter 保存。</small>
                  </label>
                )}
                {error && <div className="alert bad">{error}</div>}
                <div className="ph-form-actions">
                  <button
                    className="primary"
                    disabled={
                      saving ||
                      (selectedKind === "date"
                        ? !dateValue
                        : selectedKind === "sign" && signMode === "image"
                          ? !signFile
                          : !draft.trim())
                    }
                    onClick={() => void save(selected)}
                  >
                    {saving ? "保存中…" : "保存并下一个"}
                  </button>
                  <span className="muted small">
                    {sameCount > 1
                      ? `同一段共 ${sameCount} 处，本次只替换第 ${selected.occurrence + 1} 处`
                      : `将替换「${selected.pattern}」`}
                  </span>
                </div>
              </div>
            </>
          ) : (
            <p className="empty">从左侧选一条待填项开始。</p>
          )}
        </div>
      </div>
    </div>
  );
}