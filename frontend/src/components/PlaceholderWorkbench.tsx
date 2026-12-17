import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, type Placeholder } from "../api";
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

function keyOf(t: Placeholder) {
  return `${t.section_id}:${t.block_index}:${t.row ?? "-"}:${t.col ?? "-"}:${t.pattern}:${t.occurrence}`;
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
    const keys = new Set(todos.map(keyOf));
    if (selectedKey && keys.has(selectedKey) && filtered.some((t) => keyOf(t) === selectedKey)) {
      return;
    }
    if (pendingNext.current && keys.has(pendingNext.current)) {
      const next = pendingNext.current;
      pendingNext.current = null;
      setSelectedKey(next);
      return;
    }
    const first = filtered[0] ?? todos[0];
    if (first) setSelectedKey(keyOf(first));
  }, [todos, filtered, selectedKey]);

  const selected =
    todos.find((t) => keyOf(t) === selectedKey) ?? filtered[0] ?? todos[0] ?? null;
  const selectedId = selected ? keyOf(selected) : "";

  useEffect(() => {
    setDraft("");
    setDateValue(todayISO());
    setError(null);
  }, [selectedId]);

  async function save(t: Placeholder) {
    if (saving) return;
    const isDate = kindOf(t) === "date";
    const value = isDate ? chineseDate(dateValue) : draft.trim();
    if (!value) {
      setError(isDate ? "请先选择日期" : "请先输入内容");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await api.fillPlaceholder(tenderId, {
        section_id: t.section_id,
        version: t.version,
        block_index: t.block_index,
        pattern: t.pattern,
        value,
        row: t.row,
        col: t.col,
        occurrence: t.occurrence,
      });
      const index = todos.findIndex((x) => keyOf(x) === keyOf(t));
      const next = todos[index + 1] ?? todos[index - 1] ?? null;
      pendingNext.current = next && keyOf(next) !== keyOf(t) ? keyOf(next) : null;
      await onRefresh();
      setDraft("");
      setDateValue(todayISO());
      setFilledCount((n) => n + 1);
      onNote(`已填入「${value.length > 24 ? `${value.slice(0, 24)}…` : value}」，检查已重算。`);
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
          <p className="muted small">正文和表格里没有扫描到占位符；导出前仍建议通读一遍。</p>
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
          <small>填入后仍需实体签章</small>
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
                  const active = selected && keyOf(t) === keyOf(selected);
                  const m = KIND_META[kindOf(t)];
                  return (
                    <button
                      key={keyOf(t)}
                      className={`ph-item${active ? " active" : ""}`}
                      onClick={() => setSelectedKey(keyOf(t))}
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
                <label className="ph-form-label">
                  {selectedKind === "date" ? (
                    <>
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
                    </>
                  ) : (
                    <>
                      <span>{selectedKind === "sign" ? "填入姓名 / 单位名称" : "填入内容"}</span>
                      <textarea
                        rows={selectedKind === "sign" ? 2 : 4}
                        value={draft}
                        maxLength={2000}
                        autoFocus
                        placeholder={
                          selectedKind === "sign"
                            ? "如：张三 / 北京示例环境科技有限公司"
                            : "输入正文；换行会拆成多个段落"
                        }
                        onChange={(e) => setDraft(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void save(selected);
                        }}
                      />
                      <small className="muted">
                        {selectedKind === "sign"
                          ? "这里只填入印刷体文字，纸质版仍需本人签字或加盖红章。"
                          : "支持长文本与多行；Ctrl + Enter 快速保存。"}
                      </small>
                    </>
                  )}
                </label>
                {error && <div className="alert bad">{error}</div>}
                <div className="ph-form-actions">
                  <button
                    className="primary"
                    disabled={saving || (selectedKind === "date" ? !dateValue : !draft.trim())}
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