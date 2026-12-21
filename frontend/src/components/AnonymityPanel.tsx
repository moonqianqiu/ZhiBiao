import { useState } from "react";
import { api, type AnonymityItem, type AnonymityReport } from "../api";
import AnonymityLocationList from "./AnonymityLocationList";

const RISK_TEXT: Record<string, string> = {
  high: "高风险",
  medium: "提醒",
  low: "低优先级",
  pass: "通过",
};

const RISK_ORDER: Record<string, number> = { high: 0, medium: 1, low: 2, pass: 3 };
const MODE_OPTIONS: Array<{ key: "auto" | "open" | "dark"; label: string }> = [
  { key: "auto", label: "自动判断" },
  { key: "open", label: "明标" },
  { key: "dark", label: "暗标" },
];

function modeLabel(mode: string | undefined, labels?: Record<string, string>) {
  if (labels?.[mode || ""]) return labels[mode || ""];
  return { auto: "自动判断", open: "明标", dark: "暗标" }[mode || ""] || mode || "—";
}

function ItemCard({
  item,
  tenderId,
  busy,
  onIgnore,
}: {
  item: AnonymityItem;
  tenderId?: string;
  busy?: boolean;
  onIgnore?: (key: string, fingerprint: string) => void;
}) {
  const canIgnore = Boolean(
    tenderId && item.fingerprint && item.risk !== "pass" && item.key !== "duplicates" && onIgnore,
  );
  return (
    <div className={`anon-item ${item.risk}`}>
      <div className="anon-item-head">
        <strong>{item.label}</strong>
        <div className="anon-item-right">
          <span className={`badge ${item.risk === "high" ? "bad" : item.risk === "medium" ? "warn" : item.risk === "pass" ? "ok" : "muted"}`}>
            {RISK_TEXT[item.risk] ?? item.risk}
            {item.count > 0 ? ` · ${item.count}` : ""}
          </span>
          {canIgnore && (
            <button
              type="button"
              className="ghost small anon-ignore-btn"
              disabled={busy}
              onClick={() => onIgnore?.(item.key, item.fingerprint || "")}
            >
              已确认忽略
            </button>
          )}
        </div>
      </div>
      <p>{item.message}</p>
      {item.risk !== "pass" && <small className="muted">建议：{item.suggestion}</small>}
      {item.locations && item.locations.length > 0 && (
        <details className="anon-locs">
          <summary>查看 {item.locations.length} 处定位</summary>
          <AnonymityLocationList locations={item.locations} tenderId={tenderId} />
        </details>
      )}
    </div>
  );
}

export default function AnonymityPanel({
  report,
  loading,
  onRescan,
  title = "暗标元数据自检",
  tenderId,
  onReportChange,
  showStats = true,
}: {
  report: AnonymityReport | null;
  loading?: boolean;
  onRescan?: () => void;
  title?: string;
  tenderId?: string;
  onReportChange?: (next: AnonymityReport) => void;
  showStats?: boolean;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [showIgnored, setShowIgnored] = useState(false);

  async function changeMode(mode: "auto" | "open" | "dark") {
    if (!tenderId || busy) return;
    setBusy(`mode:${mode}`);
    setActionError(null);
    try {
      const next = await api.setAnonymityMode(tenderId, mode);
      onReportChange?.(next);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function ignore(key: string, fingerprint: string) {
    if (!tenderId || busy) return;
    setBusy(`item:${key}`);
    setActionError(null);
    try {
      const next = await api.ignoreAnonymity(tenderId, { kind: "item", key, fingerprint });
      onReportChange?.(next);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function removeIgnore(key: string) {
    if (!tenderId || busy || !key) return;
    setBusy(`item:${key}`);
    setActionError(null);
    try {
      const next = await api.removeAnonymityIgnore(tenderId, "item", key);
      onReportChange?.(next);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  if (!report) {
    return (
      <section className="panel anonymity-panel">
        <header className="panel-head">
          <div>
            <h2>{title}</h2>
            <p className="muted small">作者 / 修订 / 隐藏文字 / 页眉 Logo</p>
          </div>
          {onRescan && (
            <button className="ghost small" disabled={loading} onClick={onRescan}>
              {loading ? "扫描中…" : "开始扫描"}
            </button>
          )}
        </header>
        <p className="empty">{loading ? "正在扫描当前正文与模板…" : "还没有扫描结果。"}</p>
      </section>
    );
  }

  if (report.not_ready) {
    return (
      <section className="panel anonymity-panel">
        <header className="panel-head">
          <h2>{title}</h2>
        </header>
        <p className="empty">
          还没有生成章节，暂时无法进行暗标元数据自检。请先在「大纲」页确认大纲并生成章节，再回来检查。
        </p>
      </section>
    );
  }

  if (report.error) {
    return (
      <section className="panel anonymity-panel">
        <header className="panel-head">
          <h2>{title}</h2>
        </header>
        <div className="alert bad">暗标检查没有跑通：{report.error}</div>
      </section>
    );
  }

  const items = [...(report.items || [])].sort(
    (a, b) => (RISK_ORDER[a.risk] ?? 9) - (RISK_ORDER[b.risk] ?? 9),
  );
  const detailItems = items.filter((item) => item.key !== "duplicates");
  const activeItems = detailItems.filter((item) => item.risk !== "pass");
  const passedItems = detailItems.filter((item) => item.risk === "pass");
  const stats = report.stats || {
    high: 0,
    medium: 0,
    low: 0,
    pass: 0,
    duplicate_groups: 0,
    paragraphs: 0,
    truncated: false,
  };
  const ignoredItems = report.ignored?.items || [];
  const mode = report.mode;
  const effectiveLabel = mode ? modeLabel(mode.effective, mode.labels) : "";
  const attentionCount = (stats.medium || 0) + (stats.low || 0);

  return (
    <section className="panel anonymity-panel">
      <header className="panel-head anon-panel-head">
        <div>
          <h2>{title}</h2>
          <p className="muted small">
            {stats.paragraphs ? `已扫描 ${stats.paragraphs} 个段落` : ""}
            {report.meta?.bid_mode === "dark" ? " · 按暗标规则检查" : ""}
            {report.meta?.bid_mode === "open" ? " · 按明标规则检查" : ""}
          </p>
        </div>
        <div className="anon-head-actions">
          {mode && tenderId && (
            <div className="segmented small anon-mode-switch" role="group" aria-label="标书模式">
              {MODE_OPTIONS.map((opt) => (
                <button
                  key={opt.key}
                  type="button"
                  className={mode.selected === opt.key ? "on" : ""}
                  disabled={!!busy}
                  onClick={() => void changeMode(opt.key)}
                >
                  {busy === `mode:${opt.key}` ? "…" : opt.label}
                </button>
              ))}
            </div>
          )}
          {onRescan && (
            <button className="ghost small" disabled={loading || !!busy} onClick={onRescan}>
              {loading ? "扫描中…" : "重新扫描"}
            </button>
          )}
        </div>
      </header>

      {mode && (
        <div className="anon-mode-note">
          <div className="anon-mode-summary">
            <span>
              当前判断：<strong>{effectiveLabel}</strong>
            </span>
            <span className="muted small">
              {mode.source === "manual" ? "手动设置" : "自动识别"}
            </span>
          </div>
          {mode.evidence && mode.evidence.length > 0 ? (
            <div className="anon-mode-evidence">
              {mode.evidence.map((ev, i) => (
                <span className="tag" key={`${ev.page}-${i}`} title={ev.snippet}>
                  第 {ev.page} 页 · {ev.keyword}
                </span>
              ))}
            </div>
          ) : (
            <span className="muted small">招标文件中未发现暗标 / 匿名要求</span>
          )}
          {mode.source === "manual" && mode.auto !== mode.effective && (
            <span className="muted small">
              自动识别为{modeLabel(mode.auto, mode.labels)}，当前已手动覆盖为{effectiveLabel}。
            </span>
          )}
        </div>
      )}

      {actionError && <div className="alert bad">{actionError}</div>}

      {showStats && (
        <div className="anon-stats">
          <div className={`anon-stat ${stats.high ? "bad" : "ok"}`}>
            <small>高风险项</small>
            <strong>{stats.high}</strong>
            <em>身份 / 隐藏文字</em>
          </div>
          <div className={`anon-stat ${attentionCount ? "warn" : "ok"}`}>
            <small>提醒 / 关注</small>
            <strong>{attentionCount}</strong>
            <em>中风险 + 低优先级</em>
          </div>
          <div className="anon-stat ok">
            <small>通过项</small>
            <strong>{stats.pass}</strong>
            <em>共 {detailItems.length} 项暗标检查</em>
          </div>
        </div>
      )}

      <div className="anon-grid">
        {activeItems.map((item) => (
          <ItemCard
            key={item.key}
            item={item}
            tenderId={tenderId}
            busy={!!busy}
            onIgnore={(key, fp) => void ignore(key, fp)}
          />
        ))}
        {activeItems.length === 0 && <p className="empty">当前没有需要处理的暗标检查项。</p>}
      </div>

      {passedItems.length > 0 && (
        <details className="anon-passed">
          <summary>已通过项（{passedItems.length}）</summary>
          <div className="anon-grid">
            {passedItems.map((item) => (
              <ItemCard key={item.key} item={item} tenderId={tenderId} />
            ))}
          </div>
        </details>
      )}

      {ignoredItems.length > 0 && (
        <div className="anon-ignored-bar">
          <button
            type="button"
            className="button ghost small"
            onClick={() => setShowIgnored((v) => !v)}
          >
            {showIgnored ? "收起忽略的项目" : `查看忽略的项目（${ignoredItems.length}）`}
          </button>
          <span className="muted small">忽略项绑定当前内容指纹，正文变化后会自动重新提示</span>
        </div>
      )}

      {showIgnored && ignoredItems.length > 0 && (
        <div className="anon-ignored">
          <h3>已忽略的项目（{ignoredItems.length}）</h3>
          <ul className="anon-ignored-list">
            {ignoredItems.map((item) => (
              <li key={`item-${item.key}`}>
                <div className="anon-ignored-main">
                  <div className="anon-ignored-title">
                    <strong>{item.label}</strong>
                    <span className={`badge ${item.risk === "high" ? "bad" : item.risk === "medium" ? "warn" : "muted"}`}>
                      {RISK_TEXT[item.risk] ?? item.risk}
                      {item.count > 0 ? ` · ${item.count}` : ""}
                    </span>
                  </div>
                  <span className="muted small">{item.message}</span>
                  {item.ignored_at && <span className="muted small">忽略于 {item.ignored_at}</span>}
                </div>
                <button
                  type="button"
                  className="ghost small"
                  disabled={!!busy}
                  onClick={() => void removeIgnore(item.key)}
                >
                  {busy === `item:${item.key}` ? "处理中…" : "移除忽略"}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}