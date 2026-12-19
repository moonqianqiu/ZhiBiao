import { Link } from "react-router-dom";
import type { Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE } from "../format";
import { IconAlert, IconBook, IconChart, IconDoc, IconLayers, IconShield, IconText } from "./Icons";
import Pipeline from "./Pipeline";

const TABS = [
  { key: "facts", label: "读标台账" },
  { key: "outline", label: "大纲与正文" },
  { key: "check", label: "检查与导出" },
  { key: "documents", label: "澄清答疑" },
  { key: "decision", label: "一页纸决策单" },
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
        {tender?.has_template && <span className="badge info">已套用公司模板</span>}
      </div>
      {tender && (
        <>
          <div className="metric-chips">
            <span className="chip">
              <IconDoc width={14} height={14} /> {tender.page_count} 页原文
            </span>
            <span className="chip">
              <IconBook width={14} height={14} /> 台账 {tender.counts.facts} 条
            </span>
            <span className="chip">
              <IconChart width={14} height={14} /> 评审因素 {tender.counts.scores} 条
            </span>
            <span className="chip">
              <IconShield width={14} height={14} /> 否决 {tender.counts.rejects} 条
            </span>
            <span className="chip">
              <IconLayers width={14} height={14} /> 章节 {tender.counts.sections} 章
            </span>
            <span className="chip">
              <IconText width={14} height={14} /> 正文 {tender.counts.words.toLocaleString()} 字
            </span>
            {tender.counts.must_fix > 0 && (
              <span className="chip warn">
                <IconAlert width={14} height={14} /> 必须修 {tender.counts.must_fix} 条
              </span>
            )}
          </div>
          <div className="pipe-row">
            <Pipeline tender={tender} />
            {tender.last_export?.at && (
              <span className="muted small">
                上次导出 {tender.last_export.at.slice(0, 16).replace("T", " ")}
              </span>
            )}
          </div>
        </>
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