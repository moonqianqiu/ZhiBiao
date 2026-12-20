export const STATUS_TEXT: Record<string, string> = {
  uploaded: "已上传",
  parsed: "已解析",
  extracted: "已抽取",
  generated: "已生成",
  checked: "已检查",
  ready: "可导出",
  failed: "失败",
};

export const STATUS_TONE: Record<string, string> = {
  uploaded: "muted",
  parsed: "info",
  extracted: "info",
  generated: "info",
  checked: "ok",
  ready: "ok",
  failed: "bad",
};

export const STRATEGY_TEXT: Record<string, string> = {
  quoted: "照录",
  template: "模板",
  placeholder: "占位",
  llm: "生成",
  heading: "总标题",
};

export const STATE_TEXT: Record<string, string> = {
  pass: "通过",
  must_fix: "必须修",
  unverifiable: "无法核验",
};

export function fmtTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function fmtPages(pages: number[], max = 8): string {
  const shown = pages.slice(0, max).join("、");
  return pages.length > max ? `第 ${shown} 等页` : `第 ${shown} 页`;
}

export function fmtBytes(n: number): string {
  if (!n) return "0 B";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

/** 占位符 / 回填建议在前端的稳定定位键。 */
export function slotKey(slot: {
  section_id: number;
  block_index: number;
  row: number | null;
  col: number | null;
  pattern: string;
  occurrence: number;
}): string {
  return `${slot.section_id}:${slot.block_index}:${slot.row ?? "-"}:${slot.col ?? "-"}:${slot.pattern}:${slot.occurrence}`;
}
