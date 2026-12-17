import type { Tender } from "../api";

export interface Stage {
  key: string;
  label: string;
  done: boolean;
}

export function tenderStages(t: Tender): Stage[] {
  return [
    { key: "parse", label: "解析", done: t.page_count > 0 },
    { key: "extract", label: "抽取", done: t.counts.facts > 0 || t.counts.scores > 0 },
    { key: "outline", label: "大纲", done: t.counts.sections > 0 },
    { key: "generate", label: "生成", done: t.counts.words > 0 },
    { key: "check", label: "检查", done: t.status === "ready" && t.counts.issues > 0 },
    { key: "export", label: "导出", done: !!t.last_export },
  ];
}

export default function Pipeline({ tender, compact = false }: { tender: Tender; compact?: boolean }) {
  const stages = tenderStages(tender);
  const firstOpen = stages.findIndex((s) => !s.done);
  return (
    <div className={`pipeline${compact ? " compact" : ""}`} aria-label="处理流程">
      {stages.map((s, i) => {
        const active = firstOpen === i && (tender.job?.status === "running" || tender.job?.status === "pending");
        return (
          <div
            key={s.key}
            className={`pipe-step${s.done ? " done" : ""}${active ? " active" : ""}`}
            title={`${s.label}：${s.done ? "已完成" : active ? "进行中" : "未开始"}`}
          >
            <span className="pipe-dot">{s.done ? "✓" : i + 1}</span>
            {!compact && <span className="pipe-label">{s.label}</span>}
          </div>
        );
      })}
    </div>
  );
}