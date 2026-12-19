import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type OcrStatus, type Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE } from "../format";
import { useJob } from "../useJob";
import { IconAlert, IconBook, IconChart, IconDoc, IconLayers, IconShield, IconText } from "./Icons";
import Pipeline from "./Pipeline";

const TABS = [
  { key: "facts", label: "读标台账" },
  { key: "outline", label: "大纲与正文" },
  { key: "check", label: "检查与导出" },
  { key: "documents", label: "澄清答疑" },
  { key: "decision", label: "一页纸决策单" },
];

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
        ? { tone: "info", text: "已停止 OCR，扫描页尚未补文本，项目内容未改动。" }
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
        `把 ${dose.length} 页扫描件（${fmtPages(dose)}）渲染成图片，发送到第三方 ${host} 做 OCR 识别。`,
        "",
        "· 只送没有文本层的扫描页，已有文本的页不会发送",
        `· 单次最多 ${limit} 页${rest > 0 ? "，超出部分本轮不发，之后可再点一次继续" : ""}`,
        "· 识别完会自动重新解析并重跑整本（抽取 → 大纲 → 生成 → 自查）；手工改写过的章节会被覆盖",
        "· 多页并发识别，实测约 1~1.5 分钟/页；任务在后台跑，期间可以离开页面",
        "· 复杂表格与印章不保证准确，识别文本在页面上标注“来自 OCR”",
        "",
        "确认发送？",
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
          {ocrStatus && (scanned.length > 0 || (ocrInfo?.pages.length ?? 0) > 0 || ocrNote) && (
            <div className={`ocr-banner ${scanned.length > 0 ? "warn" : "ok"}`}>
              <div className="ocr-banner-main">
                {scanned.length > 0 ? (
                  <>
                    <strong>检测到 {scanned.length} 页扫描件（无文本层）</strong>
                    <small>
                      {fmtPages(scanned)} 目前没有可抽取的文字。
                      {ocrInfo && ocrInfo.pages.length > 0
                        ? `已有 ${ocrInfo.pages.length} 页经 OCR 补文本。`
                        : ""}
                      {ocrStatus.available
                        ? `点右侧按钮只把这些页图片发到第三方 ${ocrStatus.egress_host || "OCR 服务"}，单次最多 ${ocrStatus.max_pages} 页，多页并发（约 1~1.5 分钟/页）；表格与印章不保证准确。`
                        : `OCR 不可用：${ocrStatus.reason || "未配置"}，这些页需人工核对。`}
                    </small>
                  </>
                ) : (
                  <>
                    <strong>OCR 文本：{ocrInfo?.pages.length ?? 0} 页来自 OCR 识别</strong>
                    <small>
                      模型 {ocrInfo?.model || "OCR"}
                      {ocrInfo?.dpi ? ` · ${ocrInfo.dpi} dpi` : ""}；有文本层的页仍以原文为准。
                      {ocrInfo?.empty?.length
                        ? ` 另有 ${ocrInfo.empty.length} 页未识别出文字（${fmtPages(ocrInfo.empty)}）。`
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