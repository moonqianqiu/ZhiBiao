import { useEffect, useMemo, useState, type ReactNode } from "react";
import type { FillSuggestion } from "../api";
import { IconAlert, IconEdit, IconStamp, IconText } from "./Icons";

interface Props {
  open: boolean;
  suggestions: FillSuggestion[];
  total: number;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onApply: (items: Array<{ suggestion: FillSuggestion; value: string }>) => Promise<void>;
}

const CONF_LABEL: Record<string, string> = {
  high: "高置信",
  medium: "中置信",
  low: "低置信",
};

const CONF_ORDER: Record<string, number> = { high: 0, medium: 1, low: 2 };

function keyOf(s: FillSuggestion) {
  return `${s.section_id}:${s.block_index}:${s.row ?? "-"}:${s.col ?? "-"}:${s.pattern}:${s.occurrence}`;
}

function renderSnippet(s: FillSuggestion): ReactNode[] {
  const text = s.context || s.snippet;
  const nodes: ReactNode[] = [];
  let from = 0;
  let seen = 0;
  let key = 0;
  // 上下文太长时只保留目标占位符附近的窗口
  const pos = text.indexOf(s.pattern);
  let windowStart = 0;
  let windowEnd = text.length;
  if (pos >= 0 && text.length > 90) {
    windowStart = Math.max(0, pos - 28);
    windowEnd = Math.min(text.length, pos + s.pattern.length + 34);
  }
  if (windowStart > 0) nodes.push(<span key={key++}>…</span>);
  const slice = text.slice(windowStart, windowEnd);
  // 重新计算 target occurrence 在窗口内的序号
  let targetSeen = -1;
  let cursor = 0;
  for (let i = 0; i <= s.occurrence; i++) {
    const found = text.indexOf(s.pattern, cursor);
    if (found < 0) break;
    if (i === s.occurrence) targetSeen = found;
    cursor = found + s.pattern.length;
  }
  while (true) {
    const found = slice.indexOf(s.pattern, from);
    if (found < 0) break;
    if (found > from) nodes.push(<span key={key++}>{slice.slice(from, found)}</span>);
    const absolute = windowStart + found;
    const active = targetSeen >= 0 ? absolute === targetSeen : seen === s.occurrence;
    nodes.push(
      <mark key={key++} className={`ph-mark${active ? " active" : ""}`}>
        {s.pattern}
      </mark>,
    );
    from = found + s.pattern.length;
    seen += 1;
  }
  if (from < slice.length) nodes.push(<span key={key++}>{slice.slice(from)}</span>);
  if (windowEnd < text.length) nodes.push(<span key={key++}>…</span>);
  return nodes;
}

export default function FillPreviewModal({
  open,
  suggestions,
  total,
  busy,
  error,
  onClose,
  onApply,
}: Props) {
  const [drafts, setDrafts] = useState<Record<string, { checked: boolean; value: string }>>({});

  useEffect(() => {
    if (!open) return;
    const next: Record<string, { checked: boolean; value: string }> = {};
    for (const s of suggestions) {
      next[keyOf(s)] = { checked: s.confidence === "high", value: s.value };
    }
    setDrafts(next);
  }, [open, suggestions]);

  const ordered = useMemo(
    () =>
      [...suggestions].sort(
        (a, b) =>
          (CONF_ORDER[a.confidence] ?? 9) - (CONF_ORDER[b.confidence] ?? 9) ||
          a.seq - b.seq ||
          a.occurrence - b.occurrence,
      ),
    [suggestions],
  );

  const stats = useMemo(() => {
    const high = suggestions.filter((s) => s.confidence === "high").length;
    const medium = suggestions.filter((s) => s.confidence === "medium").length;
    const low = suggestions.filter((s) => s.confidence === "low").length;
    return { high, medium, low, manual: Math.max(total - suggestions.length, 0) };
  }, [suggestions, total]);

  const selected = ordered.filter((s) => drafts[keyOf(s)]?.checked);
  const selectable = ordered.length;
  const signCount = selected.filter((s) => s.kind === "sign").length;

  if (!open) return null;

  const pct = (n: number) => `${total > 0 ? Math.min(100, (n / total) * 100) : 0}%`;

  return (
    <div className="fp-overlay" role="dialog" aria-modal="true" aria-label="自动填写预览" onClick={() => !busy && onClose()}>
      <div className="fp-modal" onClick={(e) => e.stopPropagation()}>
        <header className="fp-head">
          <div>
            <p className="eyebrow">待填清单 · 智能回填</p>
            <h2>自动填写预览</h2>
            <p className="muted small">
              从投标人资料与招标文件台账生成建议值；默认勾选高置信项，中低置信项请核对后再勾选。
            </p>
          </div>
          <button className="ghost small" disabled={busy} onClick={onClose}>
            关闭
          </button>
        </header>

        <div className="fp-stats">
          <div className="fp-stat">
            <span>待填空位</span>
            <strong>{total}</strong>
            <small>本页扫描到的全部空位</small>
          </div>
          <div className="fp-stat ok">
            <span>高置信可回填</span>
            <strong>{stats.high}</strong>
            <small>默认勾选，可直接批量填入</small>
          </div>
          <div className="fp-stat warn">
            <span>建议确认</span>
            <strong>{stats.medium}</strong>
            <small>地址、范围等易歧义字段</small>
          </div>
          <div className="fp-stat low">
            <span>默认 / 低置信</span>
            <strong>{stats.low}</strong>
            <small>如日期，需人工核对</small>
          </div>
          <div className="fp-stat manual">
            <span>仍需人工</span>
            <strong>{stats.manual}</strong>
            <small>无匹配字段，手动填写</small>
          </div>
        </div>

        <div className="fp-coverage">
          <div className="fp-bar" aria-hidden="true">
            {stats.high > 0 && <span className="seg high" style={{ width: pct(stats.high) }} />}
            {stats.medium > 0 && <span className="seg medium" style={{ width: pct(stats.medium) }} />}
            {stats.low > 0 && <span className="seg low" style={{ width: pct(stats.low) }} />}
            {stats.manual > 0 && <span className="seg manual" style={{ width: pct(stats.manual) }} />}
          </div>
          <div className="fp-bar-legend">
            <span><i className="dot high" /> 高置信 {stats.high}</span>
            <span><i className="dot medium" /> 中置信 {stats.medium}</span>
            <span><i className="dot low" /> 低置信 {stats.low}</span>
            <span><i className="dot manual" /> 需人工 {stats.manual}</span>
            <em>高置信覆盖率 {total > 0 ? Math.round((stats.high / total) * 100) : 0}%</em>
          </div>
        </div>

        <div className="fp-toolbar">
          <span className="muted small">共 {suggestions.length} 条建议，已选 {selected.length} 条</span>
          <div className="fp-toolbar-actions">
            <button
              className="link small"
              disabled={busy || selectable === 0}
              onClick={() =>
                setDrafts((d) => {
                  const next = { ...d };
                  for (const s of suggestions) next[keyOf(s)] = { ...next[keyOf(s)], checked: true };
                  return next;
                })
              }
            >
              全选
            </button>
            <button
              className="link small"
              disabled={busy || selectable === 0}
              onClick={() =>
                setDrafts((d) => {
                  const next = { ...d };
                  for (const s of suggestions) next[keyOf(s)] = { ...next[keyOf(s)], checked: false };
                  return next;
                })
              }
            >
              清空
            </button>
          </div>
        </div>

        {error && <div className="alert bad">{error}</div>}

        <div className="fp-list">
          {ordered.length === 0 ? (
            <div className="fp-empty">
              <span className="fp-empty-icon">
                <IconAlert width={22} height={22} />
              </span>
              <div>
                <strong>暂时没有可以自动匹配的空位</strong>
                <p className="muted small">
                  可以到「投标人资料」补全单位名称、法定代表人、授权代表、资质证书等字段，再回来看覆盖率。
                </p>
              </div>
            </div>
          ) : (
            ordered.map((s) => {
              const key = keyOf(s);
              const draft = drafts[key] ?? { checked: false, value: s.value };
              return (
                <div key={key} className={`fp-row conf-${s.confidence}${draft.checked ? " checked" : ""}`}>
                  <label className="fp-check" title="勾选后批量填入">
                    <input
                      type="checkbox"
                      checked={draft.checked}
                      onChange={(e) =>
                        setDrafts((d) => ({
                          ...d,
                          [key]: { ...draft, checked: e.target.checked },
                        }))
                      }
                    />
                  </label>
                  <div className="fp-main">
                    <div className="fp-row-head">
                      <span className="fp-field">{s.field_label}</span>
                      <span className={`fp-conf ${s.confidence}`}>
                        {CONF_LABEL[s.confidence] ?? s.confidence}
                      </span>
                      {s.source_label && <span className="fp-source">来源：{s.source_label}</span>}
                      {s.kind === "sign" && (
                        <span className="fp-sign">
                          <IconStamp width={12} height={12} /> 签章类 · 回填后仍需手签/盖章
                        </span>
                      )}
                      {s.kind === "date" && (
                        <span className="fp-kind">
                          <IconText width={12} height={12} /> 日期
                        </span>
                      )}
                      <span className="fp-chapter">
                        第 {s.seq} 章《{s.title}》 · {s.location}
                      </span>
                    </div>
                    <div className="fp-snippet">{renderSnippet(s)}</div>
                    <div className="fp-edit">
                      <span>
                        <IconEdit width={13} height={13} /> 填入内容
                      </span>
                      <input
                        value={draft.value}
                        disabled={!draft.checked || busy}
                        onChange={(e) =>
                          setDrafts((d) => ({
                            ...d,
                            [key]: { ...draft, value: e.target.value },
                          }))
                        }
                      />
                    </div>
                    {s.note && <small className="fp-note">{s.note}</small>}
                  </div>
                </div>
              );
            })
          )}
        </div>

        <footer className="fp-foot">
          <span className="muted small">
            {signCount > 0
              ? `已选中有 ${signCount} 处签字/盖章类空位，只填入印刷体文字，纸质版仍需补签或盖章。`
              : "少量空位需要人工填写；回填后检查会自动重算。"}
          </span>
          <div className="fp-foot-actions">
            <button className="ghost" disabled={busy} onClick={onClose}>
              取消
            </button>
            <button
              className="primary"
              disabled={busy || selected.length === 0 || selected.some((s) => !(drafts[keyOf(s)]?.value || "").trim())}
              onClick={() =>
                void onApply(
                  selected.map((s) => ({
                    suggestion: s,
                    value: (drafts[keyOf(s)]?.value || "").trim(),
                  })),
                )
              }
            >
              {busy ? "回填中…" : `填入所选 ${selected.length} 处`}
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}