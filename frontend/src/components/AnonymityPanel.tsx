import type { AnonymityItem, AnonymityReport } from "../api";

const RISK_TEXT: Record<string, string> = {
  high: "高风险",
  medium: "提醒",
  low: "低",
  pass: "通过",
};

const RISK_ORDER: Record<string, number> = { high: 0, medium: 1, low: 2, pass: 3 };

function ItemCard({ item }: { item: AnonymityItem }) {
  return (
    <div className={`anon-item ${item.risk}`}>
      <div className="anon-item-head">
        <strong>{item.label}</strong>
        <span className={`badge ${item.risk === "high" ? "bad" : item.risk === "medium" ? "warn" : item.risk === "pass" ? "ok" : "muted"}`}>
          {RISK_TEXT[item.risk] ?? item.risk}
          {item.count > 0 ? ` · ${item.count}` : ""}
        </span>
      </div>
      <p>{item.message}</p>
      {item.risk !== "pass" && <small className="muted">建议：{item.suggestion}</small>}
      {item.locations && item.locations.length > 0 && (
        <details className="anon-locs">
          <summary>查看 {item.locations.length} 处定位</summary>
          <ul>
            {item.locations.map((loc, i) => (
              <li key={`${loc.where}-${i}`}>
                <span className="muted small">{loc.where}</span>
                <div className="anon-snippet">{loc.snippet}</div>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export default function AnonymityPanel({
  report,
  loading,
  onRescan,
  title = "暗标元数据与内部重复自检",
}: {
  report: AnonymityReport | null;
  loading?: boolean;
  onRescan?: () => void;
  title?: string;
}) {
  if (!report) {
    return (
      <section className="panel anonymity-panel">
        <header className="panel-head">
          <div>
            <h2>{title}</h2>
            <p className="muted small">本地解析 docx，检查作者/修订/隐藏文字/页眉 Logo 与内部重复段落。</p>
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
  const stats = report.stats || { high: 0, medium: 0, low: 0, pass: 0, duplicate_groups: 0, paragraphs: 0, truncated: false };
  const duplicates = report.duplicates || [];

  return (
    <section className="panel anonymity-panel">
      <header className="panel-head">
        <div>
          <h2>{title}</h2>
          <p className="muted small">
            独立检查包，不占 24 条规则编号；只读本地 docx，不上传正文。
            {stats.paragraphs ? ` 已扫描 ${stats.paragraphs} 个段落。` : ""}
          </p>
        </div>
        {onRescan && (
          <button className="ghost small" disabled={loading} onClick={onRescan}>
            {loading ? "扫描中…" : "重新扫描"}
          </button>
        )}
      </header>

      <div className="anon-stats">
        <div className={`anon-stat ${stats.high ? "bad" : "ok"}`}>
          <small>高风险项</small>
          <strong>{stats.high}</strong>
          <em>身份 / 隐藏文字</em>
        </div>
        <div className={`anon-stat ${stats.medium ? "warn" : "ok"}`}>
          <small>需关注</small>
          <strong>{stats.medium}</strong>
          <em>批注 / 修订 / 重复</em>
        </div>
        <div className="anon-stat">
          <small>重复段落组</small>
          <strong>{stats.duplicate_groups}</strong>
          <em>同文档内部比对</em>
        </div>
        <div className="anon-stat ok">
          <small>通过项</small>
          <strong>{stats.pass}</strong>
          <em>共 {report.items.length} 项检查</em>
        </div>
      </div>

      <div className="anon-grid">
        {items.map((item) => (
          <ItemCard key={item.key} item={item} />
        ))}
      </div>

      {duplicates.length > 0 && (
        <div className="dup-list">
          <h3>内部重复段落（{duplicates.length} 组）</h3>
          {duplicates.map((g, i) => (
            <div className={`dup-group ${g.kind}`} key={i}>
              <div className="dup-head">
                <span className={`badge ${g.kind === "exact" ? "warn" : "muted"}`}>
                  {g.kind === "exact" ? "完全重复" : "高相似"}
                </span>
                <span className="muted small">
                  {g.kind === "similar" ? `相似度 ${(g.similarity * 100).toFixed(0)}% · ` : ""}
                  出现 {g.count} 次
                </span>
              </div>
              <ol>
                {g.locations.map((loc, k) => (
                  <li key={k}>
                    <span className="muted small">{loc.where}</span>
                    <div className="anon-snippet">{loc.snippet}</div>
                  </li>
                ))}
              </ol>
            </div>
          ))}
        </div>
      )}

      {stats.truncated && (
        <p className="muted small">段落数量较多，本次只比对了前 700 个候选段落；结果仅作提示。</p>
      )}
    </section>
  );
}