import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type OcrStatus, type Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE } from "../format";
import { useJob } from "../useJob";
import { IconAlert } from "./Icons";
import Pipeline from "./Pipeline";

export type FlowKey = "overview" | "facts" | "outline" | "workflow" | "check" | "export";

const FLOW_STEPS: Array<{ key: FlowKey; label: string; hint: string }> = [
  { key: "overview", label: "项目总览", hint: "风险、进度与 AI 参与" },
  { key: "facts", label: "读标要求", hint: "台账、评分、红线与澄清" },
  { key: "outline", label: "大纲与正文", hint: "写作与逐章修改" },
  { key: "workflow", label: "AI 流程", hint: "自动写作、审查与修复追踪" },
  { key: "check", label: "检查", hint: "规则、AI 审查与待填项" },
  { key: "export", label: "导出", hint: "标书、自查表与历史" },
];

function fmtPages(pages: number[], max = 8): string {
  const shown = pages.slice(0, max).join("、");
  return pages.length > max ? `第 ${shown} 等页` : `第 ${shown} 页`;
}

export default function TenderHeader({ tender, active }: { tender: Tender | null; active: FlowKey }) {
  const base = tender ? `/tenders/${tender.id}` : "";
  const tenderId = tender?.id;
  const tenderStatus = tender?.status;
  const [ocrStatus, setOcrStatus] = useState<OcrStatus | null>(null);
  const [ocrJobId, setOcrJobId] = useState<string | null>(null);
  const [ocrSubmitting, setOcrSubmitting] = useState(false);
  const [ocrNote, setOcrNote] = useState<{ tone: "bad" | "info"; text: string } | null>(null);

  const loadOcr = useCallback(() => {
    if (!tenderId) return;
    api
      .ocrStatus(tenderId)
      .then(setOcrStatus)
      .catch(() => undefined);
  }, [tenderId]);

  useEffect(() => {
    setOcrNote(null);
    loadOcr();
  }, [loadOcr, tenderStatus]);

  // 用户离开页面再回来时，如果 OCR 任务还在跑，接着订阅它的进度
  const runningJob =
    tender?.job &&
    tender.job.kind === "ocr" &&
    (tender.job.status === "pending" || tender.job.status === "running")
      ? tender.job
      : null;
  const runningJobId = runningJob?.id;
  useEffect(() => {
    if (runningJobId) setOcrJobId((cur) => cur ?? runningJobId);
  }, [runningJobId]);

  const job = useJob(ocrJobId, (done) => {
    setOcrJobId(null);
    if (done.status === "done") {
      // 整本已重跑完：刷新页面让台账、章节、检查一起更新
      window.location.reload();
      return;
    }
    setOcrNote(
      done.status === "cancelled"
        ? { tone: "info", text: "已停止 OCR。" }
        : { tone: "bad", text: `OCR 失败：${done.error ?? "未知错误"}` },
    );
    loadOcr();
  });

  async function startOcr() {
    if (!tender || !ocrStatus || ocrSubmitting) return;
    const pending = ocrStatus.scanned_pages;
    if (!pending.length) return;
    const limit = Math.max(ocrStatus.max_pages || 1, 1);
    const dose = pending.slice(0, limit);
    const rest = pending.length - dose.length;
    const host = ocrStatus.egress_host || "第三方 OCR 服务";
    const ok = window.confirm(
      [
        `对 ${dose.length} 页扫描件（${fmtPages(dose)}）做 OCR：页面图片将发送到第三方 ${host}。`,
        "",
        "· 仅发送无文本层的扫描页",
        `· 单次最多 ${limit} 页${rest > 0 ? "，其余下次继续" : ""}`,
        "· 完成后自动重跑整本，手工改写过的章节会被覆盖",
        "",
        "确认继续？",
      ].join("\n"),
    );
    if (!ok) return;
    setOcrSubmitting(true);
    setOcrNote(null);
    try {
      const next = await api.startOcr(tender.id);
      setOcrJobId(next.id);
      loadOcr();
    } catch (e) {
      setOcrNote({ tone: "bad", text: (e as Error).message });
    } finally {
      setOcrSubmitting(false);
    }
  }

  const scanned = ocrStatus?.scanned_pages ?? [];
  const ocrInfo = ocrStatus?.ocr ?? null;
  const liveJob = job && ocrJobId && job.id === ocrJobId ? job : null;
  const jobActive =
    Boolean(ocrJobId) && (!liveJob || liveJob.status === "pending" || liveJob.status === "running");
  const ocrPct = liveJob ? liveJob.progress : 0;

  return (
    <div className="tender-head">
      <div className="tender-top">
        <div className="tender-title-block">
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
            {tender?.has_template && <span className="badge info">公司模板</span>}
          </div>
          {tender && (
            <p className="tender-summary">
              {tender.page_count} 页原文 · 台账 {tender.counts.facts} 条 · 评审因素 {tender.counts.scores} 条 ·
              否决 {tender.counts.rejects} 条 · {tender.counts.sections} 章 / {tender.counts.words.toLocaleString()} 字
            </p>
          )}
        </div>
        {tender && (
          <div className="tender-head-right">
            {tender.counts.must_fix > 0 && (
              <span className="chip warn">
                <IconAlert width={14} height={14} /> 必须修 {tender.counts.must_fix} 条
              </span>
            )}
            {tender.last_export?.at && (
              <span className="muted small">
                上次导出 {tender.last_export.at.slice(0, 16).replace("T", " ")}
              </span>
            )}
          </div>
        )}
      </div>
      {tender && (
        <>
          <div className="pipe-row">
            <Pipeline tender={tender} />
          </div>
          {ocrStatus && (scanned.length > 0 || (ocrInfo?.pages.length ?? 0) > 0 || ocrNote) && (
            <div className={`ocr-banner ${scanned.length > 0 ? "warn" : "ok"}`}>
              <div className="ocr-banner-main">
                {scanned.length > 0 ? (
                  <>
                    <strong>检测到 {scanned.length} 页扫描件（无文本层）</strong>
                    <small>
                      {fmtPages(scanned)} 暂无文本
                      {ocrInfo && ocrInfo.pages.length > 0 ? `；已有 ${ocrInfo.pages.length} 页经 OCR 补文本` : ""}
                      {ocrStatus.available ? "" : `；OCR 不可用：${ocrStatus.reason || "未配置"}`}
                    </small>
                  </>
                ) : (
                  <>
                    <strong>OCR 文本：{ocrInfo?.pages.length ?? 0} 页来自 OCR 识别</strong>
                    <small>
                      {ocrInfo?.model || "OCR"}
                      {ocrInfo?.dpi ? ` · ${ocrInfo.dpi} dpi` : ""}
                      {ocrInfo?.empty?.length
                        ? ` · ${ocrInfo.empty.length} 页未识别出文字（${fmtPages(ocrInfo.empty)}）`
                        : ""}
                    </small>
                  </>
                )}
                {ocrNote && (
                  <small className={ocrNote.tone === "bad" ? "ocr-banner-err" : ""}>
                    {ocrNote.text}
                  </small>
                )}
              </div>
              {scanned.length > 0 && (
                <div className="ocr-banner-side">
                  {jobActive ? (
                    <>
                      <div className="progress">
                        <div className="bar" style={{ width: `${Math.max(ocrPct, 2)}%` }} />
                      </div>
                      <span className="small">
                        {liveJob && liveJob.status === "pending"
                          ? "已入队，等待 worker…"
                          : `${ocrPct}% · ${ocrPct <= 42 ? "OCR 识别扫描页" : "重新解析并重跑整本"}`}
                      </span>
                    </>
                  ) : (
                    <button
                      className="button primary small"
                      disabled={ocrSubmitting || !ocrStatus.available}
                      title={ocrStatus.available ? undefined : ocrStatus.reason}
                      onClick={() => void startOcr()}
                    >
                      {ocrSubmitting
                        ? "提交中…"
                        : `OCR 识别 ${Math.min(scanned.length, Math.max(ocrStatus.max_pages, 1))} 页`}
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
        </>
      )}
      <nav className="flow-nav" aria-label="项目导航">
        <div className="flow-steps">
          {FLOW_STEPS.map((s) => (
            <Link
              key={s.key}
              to={`${base}/${s.key}`}
              className={`flow-step${active === s.key ? " active" : ""}`}
              aria-current={active === s.key ? "page" : undefined}
              title={s.hint}
            >
              <span className="flow-copy">
                <strong>{s.label}</strong>
              </span>
              {s.key === "check" && tender && tender.counts.must_fix > 0 && (
                <em className="flow-badge">{tender.counts.must_fix}</em>
              )}
              {s.key === "workflow" && tender?.workflow && (
                <em className="flow-badge">
                  {tender.workflow.status === "awaiting_user"
                    ? "!"
                    : tender.workflow.status === "running" || tender.workflow.status === "queued"
                      ? "…"
                      : "✓"}
                </em>
              )}
            </Link>
          ))}
        </div>
      </nav>
    </div>
  );
}