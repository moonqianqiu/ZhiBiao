import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type OcrStatus, type Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE } from "../format";
import { useJob } from "../useJob";
import { IconAlert } from "./Icons";
import Pipeline from "./Pipeline";

const FLOW_STEPS = [
  { key: "facts", label: "读标要求", hint: "核对台账、评分与红线" },
  { key: "outline", label: "大纲与正文", hint: "写作与逐章修改" },
  { key: "check", label: "检查与导出", hint: "处理问题并导出" },
  { key: "decision", label: "决策单", hint: "一页纸汇总" },
];

const NEXT_STEP: Record<string, { key: string; label: string }> = {
  facts: { key: "outline", label: "大纲与正文" },
  outline: { key: "check", label: "检查与导出" },
  check: { key: "decision", label: "一页纸决策单" },
  documents: { key: "facts", label: "读标要求" },
};

function fmtPages(pages: number[], max = 8): string {
  const shown = pages.slice(0, max).join("、");
  return pages.length > max ? `第 ${shown} 等页` : `第 ${shown} 页`;
}

export default function TenderHeader({ tender, active }: { tender: Tender | null; active: string }) {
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
  const nextStep = NEXT_STEP[active] ?? null;
  const stepIndex = FLOW_STEPS.findIndex((s) => s.key === active);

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
      <nav className="flow-nav" aria-label="项目步骤">
        <div className="flow-steps">
          {FLOW_STEPS.map((s, i) => (
            <Link
              key={s.key}
              to={`${base}/${s.key}`}
              className={`flow-step${active === s.key ? " active" : ""}${stepIndex > i ? " done" : ""}`}
              aria-current={active === s.key ? "step" : undefined}
            >
              <span className="flow-num">{i + 1}</span>
              <span className="flow-copy">
                <strong>{s.label}</strong>
                <small>{s.hint}</small>
              </span>
              {s.key === "check" && tender && tender.counts.must_fix > 0 && (
                <em className="flow-badge">{tender.counts.must_fix}</em>
              )}
            </Link>
          ))}
        </div>
        <div className="flow-side">
          <Link
            to={`${base}/documents`}
            className={`flow-aux${active === "documents" ? " active" : ""}`}
          >
            澄清答疑
          </Link>
          {nextStep && (
            <Link to={`${base}/${nextStep.key}`} className="flow-next">
              下一步：{nextStep.label} →
            </Link>
          )}
        </div>
      </nav>
    </div>
  );
}