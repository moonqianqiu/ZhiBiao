import { Link } from "react-router-dom";
import type { Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE } from "../format";

const TABS = [
  { key: "facts", label: "读标台账" },
  { key: "outline", label: "大纲与正文" },
  { key: "check", label: "检查与导出" },
];

export default function TenderHeader({ tender, active }: { tender: Tender | null; active: string }) {
  const base = tender ? `/tenders/${tender.id}` : "";
  return (
    <div className="tender-head">
      <Link to="/" className="back">
        ← 全部项目
      </Link>
      <div className="title-row">
        <h1>{tender?.filename ?? "加载中…"}</h1>
        {tender && (
          <span className={`badge ${STATUS_TONE[tender.status] ?? "muted"}`}>
            {STATUS_TEXT[tender.status] ?? tender.status}
          </span>
        )}
      </div>
      {tender && (
        <p className="meta">
          {tender.page_count} 页 · 台账 {tender.counts.facts} 条 · 评审因素 {tender.counts.scores} 条 ·
          否决 {tender.counts.rejects} 条 · 正文 {tender.counts.words.toLocaleString()} 字
        </p>
      )}
      <nav className="tabs">
        {TABS.map((t) => (
          <Link key={t.key} to={`${base}/${t.key}`} className={active === t.key ? "active" : ""}>
            {t.label}
          </Link>
        ))}
      </nav>
    </div>
  );
}
