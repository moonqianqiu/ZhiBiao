import { useState } from "react";
import { api, type AnonymityReport, type DuplicateGroup } from "../api";
import AnonymityLocationList from "./AnonymityLocationList";

const CATEGORY_LABEL: Record<string, string> = {
  content: "正文实质",
  format: "格式章",
  template: "模板说明",
};
const CATEGORY_TONE: Record<string, string> = {
  content: "bad",
  format: "warn",
  template: "muted",
};

function categoryOf(group: DuplicateGroup) {
  return CATEGORY_LABEL[group.category || "content"] ?? group.category_label ?? "正文实质";
}

function kindOf(group: DuplicateGroup) {
  if (group.kind === "exact") return "完全一致";
  return `高相似${group.kind === "similar" ? ` ${Math.round((group.similarity || 0) * 100)}%` : ""}`;
}

function DuplicateCard({
  group,
  tenderId,
  busy,
  onIgnore,
}: {
  group: DuplicateGroup;
  tenderId?: string;
  busy?: boolean;
  onIgnore?: (key: string, fingerprint: string) => void;
}) {
  const canIgnore = Boolean(tenderId && group.id && group.fingerprint && onIgnore);
  return (
    <div className={`dup-group ${group.kind} cat-${group.category || "content"}`}>
      <div className="dup-head">
        <div className="dup-badges">
          <span className="dup-dim">位置分类</span>
          <span className={`badge ${CATEGORY_TONE[group.category || "content"] ?? "muted"}`}>
            {categoryOf(group)}
          </span>
          <span className="dup-dim">匹配程度</span>
          <span className={`badge ${group.kind === "exact" ? "warn" : "muted"}`}>{kindOf(group)}</span>
          <span className="muted small">出现 {group.count} 次</span>
        </div>
        {canIgnore && (
          <button
            type="button"
            className="ghost small"
            disabled={busy}
            onClick={() => onIgnore?.(group.id || "", group.fingerprint || "")}
          >
            接受此重复
          </button>
        )}
      </div>
      <AnonymityLocationList locations={group.locations || []} tenderId={tenderId} />
    </div>
  );
}

export default function DuplicatePanel({
  report,
  loading,
  title = "内部重复段落",
  tenderId,
  onReportChange,
}: {
  report: AnonymityReport | null;
  loading?: boolean;
  title?: string;
  tenderId?: string;
  onReportChange?: (next: AnonymityReport) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [showIgnored, setShowIgnored] = useState(false);

  async function ignore(key: string, fingerprint: string) {
    if (!tenderId || busy) return;
    setBusy(`duplicate:${key}`);
    setActionError(null);
    try {
      const next = await api.ignoreAnonymity(tenderId, { kind: "duplicate", key, fingerprint });
      onReportChange?.(next);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function acceptAll() {
    if (!tenderId || busy || !report) return;
    const items = (report.duplicates || [])
      .map((g) => ({ key: g.id || "", fingerprint: g.fingerprint || "" }))
      .filter((g) => g.key && g.fingerprint);
    if (items.length === 0) return;
    setBusy("duplicates:all");
    setActionError(null);
    try {
      const next = await api.ignoreAnonymityDuplicates(tenderId, items);
      onReportChange?.(next);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function removeIgnore(key: string) {
    if (!tenderId || busy || !key) return;
    setBusy(`duplicate:${key}`);
    setActionError(null);
    try {
      const next = await api.removeAnonymityIgnore(tenderId, "duplicate", key);
      onReportChange?.(next);
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  if (!report) {
    return (
      <section className="panel anonymity-panel duplicates-panel">
        <header className="panel-head">
          <div>
            <h2>{title}</h2>
            <p className="muted small">同文档内部比对，检查正文实质、格式章与模板说明中的重复表述</p>
          </div>
        </header>
        <p className="empty">{loading ? "正在读取内部重复扫描结果…" : "还没有扫描结果。"}</p>
      </section>
    );
  }

  if (report.not_ready) {
    return (
      <section className="panel anonymity-panel duplicates-panel">
        <header className="panel-head">
          <h2>{title}</h2>
        </header>
        <p className="empty">还没有生成章节，暂无内部重复扫描结果。</p>
      </section>
    );
  }

  if (report.error) {
    return (
      <section className="panel anonymity-panel duplicates-panel">
        <header className="panel-head">
          <h2>{title}</h2>
        </header>
        <div className="alert bad">内部重复检查没有跑通：{report.error}</div>
      </section>
    );
  }

  const duplicates = report.duplicates || [];
  const cats = { content: 0, format: 0, template: 0 };
  let exact = 0;
  for (const group of duplicates) {
    const category = group.category || "content";
    if (category === "format") cats.format += 1;
    else if (category === "template") cats.template += 1;
    else cats.content += 1;
    if (group.kind === "exact") exact += 1;
  }
  const ignoredDuplicates = report.ignored?.duplicates || [];

  return (
    <section className="panel anonymity-panel duplicates-panel">
      <header className="panel-head anon-panel-head">
        <div>
          <h2>{title}</h2>
          <p className="muted small">
            同文档内部比对 · 位置分类与匹配程度分开标注；格式章 / 模板说明重复可逐组确认接受。
          </p>
        </div>
        {tenderId && duplicates.length > 0 && (
          <button
            type="button"
            className="ghost small"
            disabled={!!busy}
            onClick={() => void acceptAll()}
          >
            {busy === "duplicates:all" ? "处理中…" : `全部接受重复（${duplicates.length}）`}
          </button>
        )}
      </header>

      {actionError && <div className="alert bad">{actionError}</div>}

      {duplicates.length > 0 && (
        <>
          <div className="dup-summary">
            <span>
              <em>位置分类</em>正文实质 {cats.content} · 格式章 {cats.format} · 模板说明 {cats.template}
            </span>
            <span>
              <em>匹配程度</em>完全一致 {exact} · 高相似 {duplicates.length - exact}
            </span>
          </div>
          <div className="dup-list">
            {duplicates.map((group, i) => (
              <DuplicateCard
                key={group.id || i}
                group={group}
                tenderId={tenderId}
                busy={!!busy}
                onIgnore={(key, fingerprint) => void ignore(key, fingerprint)}
              />
            ))}
          </div>
        </>
      )}

      {duplicates.length === 0 && (
        <p className="empty">
          {ignoredDuplicates.length > 0 ? "当前没有待确认的重复段落。" : "未发现重复或高相似段落。"}
        </p>
      )}

      {ignoredDuplicates.length > 0 && (
        <div className="anon-ignored-bar">
          <button
            type="button"
            className="button ghost small"
            onClick={() => setShowIgnored((v) => !v)}
          >
            {showIgnored ? "收起已忽略的重复" : `查看已忽略的重复（${ignoredDuplicates.length}）`}
          </button>
          <span className="muted small">忽略项绑定当前内容指纹，正文变化后会自动重新提示</span>
        </div>
      )}

      {showIgnored && ignoredDuplicates.length > 0 && (
        <div className="anon-ignored">
          <h3>已忽略的重复段落（{ignoredDuplicates.length}）</h3>
          <ul className="anon-ignored-list">
            {ignoredDuplicates.map((group, i) => (
              <li key={`dup-${group.id || i}`}>
                <div className="anon-ignored-main">
                  <div className="anon-ignored-title">
                    <strong>{categoryOf(group)}</strong>
                    <span className={`badge ${CATEGORY_TONE[group.category || "content"] ?? "muted"}`}>
                      {kindOf(group)}
                    </span>
                  </div>
                  <span className="muted small anon-ignored-preview">{group.preview}</span>
                  {group.ignored_at && <span className="muted small">忽略于 {group.ignored_at}</span>}
                </div>
                <button
                  type="button"
                  className="ghost small"
                  disabled={!!busy || !group.id}
                  onClick={() => void removeIgnore(group.id || "")}
                >
                  {busy === `duplicate:${group.id}` ? "处理中…" : "移除忽略"}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}