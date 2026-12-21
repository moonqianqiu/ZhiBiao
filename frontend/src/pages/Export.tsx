import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type BidTemplate, type ExportRecord, type TemplateMode } from "../api";
import TenderHeader from "../components/TenderHeader";
import { useJob } from "../useJob";
import { useTender } from "../useTender";

const MODE_LABEL: Record<TemplateMode, string> = { open: "明标", dark: "暗标", both: "通用" };

export default function ExportPage() {
  const { id } = useParams();
  const { tender, reload } = useTender(id);
  const [toc, setToc] = useState(false);
  const [verify, setVerify] = useState(false);
  const [checklist, setChecklist] = useState(true);
  const [exportJobId, setExportJobId] = useState<string | null>(null);
  const [templates, setTemplates] = useState<BidTemplate[]>([]);
  const [templateBusy, setTemplateBusy] = useState(false);
  const [history, setHistory] = useState<ExportRecord[]>([]);
  const [deleting, setDeleting] = useState(false);
  const [pendingTech, setPendingTech] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  async function refreshHistory() {
    if (!id) return;
    try {
      const h = await api.exportHistory(id);
      setHistory(h.items || []);
    } catch {
      setHistory([]);
    }
  }

  useEffect(() => {
    if (!id) return;
    setError(null);
    setNote(null);
    void refreshHistory();
    api
      .templates()
      .then((res) => setTemplates(res.items || []))
      .catch(() => setTemplates([]));
    api
      .techParams(id)
      .then((res) => setPendingTech((res.items || []).filter((item) => item.needs_actual_value).length))
      .catch(() => setPendingTech(0));
  }, [id]);

  const exportJob = useJob(exportJobId, (job) => {
    setExportJobId(null);
    if (job.status === "cancelled") {
      setNote("任务已停止，可以重新导出。");
      return;
    }
    if (job.status === "failed") {
      setError(`导出失败：${job.error || "未知错误"}`);
      return;
    }
    setNote(
      verify
        ? "导出完成，可下载成品；页码核对结果已重新读取，R19 状态同步更新。"
        : "导出完成，可下载成品。",
    );
    void refreshHistory();
    reload();
  });
  const exporting = !!exportJobId;
  const exportRunning = exportJob?.status === "running";
  const canExport = !!tender?.can_export;

  async function startExport() {
    if (!id || exporting) return;
    setError(null);
    setNote(null);
    try {
      const job = await api.exportJob(id, toc, verify, checklist);
      setExportJobId(job.id);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function cancelExport() {
    if (!exportJobId) return;
    try {
      const result = await api.cancelJob(exportJobId);
      setNote(
        result.cancelled
          ? "已取消排队，可以重新导出。"
          : "已请求停止，当前步骤结束后中止；导出已经写完的话会照常留下成品。",
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function changeTemplate(value: string) {
    if (!id || templateBusy) return;
    setError(null);
    setNote(null);
    setTemplateBusy(true);
    try {
      const updated = await api.selectTemplate(id, value);
      const prefix =
        updated.template_selected === "auto"
          ? "已切回自动推荐"
          : updated.template_selected === "builtin"
            ? "已选择内置版式"
            : "已切换模板";
      setNote(
        `${prefix}：当前使用《${updated.template_name || "内置版式"}》${
          updated.template_reason ? `（${updated.template_reason}）` : ""
        }。`,
      );
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setTemplateBusy(false);
    }
  }

  async function deleteHistoryItem(file: string) {
    if (!id || deleting) return;
    setDeleting(true);
    setError(null);
    setNote(null);
    try {
      const res = await api.deleteExportHistory(id, file);
      setNote(res.removed ? "已删除这份成品。" : "这份成品不在历史里，可能已经被删。");
      await refreshHistory();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDeleting(false);
    }
  }

  async function pruneHistory() {
    if (!id || deleting) return;
    setDeleting(true);
    setError(null);
    setNote(null);
    try {
      const res = await api.pruneExportHistory(id, 1);
      setNote(
        res.removed ? `已清理 ${res.removed} 份旧成品，保留最新一份。` : "没有可清理的旧成品。",
      );
      await refreshHistory();
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDeleting(false);
    }
  }

  return (
    <div className="page">
      <TenderHeader tender={tender} active="export" />

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      {tender && !canExport && (
        <div className="alert warn export-gate">
          <span>当前还有阻断问题，导出前需要先处理完喵。</span>
          <Link className="button ghost small" to={`/tenders/${tender.id}/check`}>
            去检查页处理 →
          </Link>
        </div>
      )}

      {pendingTech > 0 && (
        <div className="alert warn export-gate">
          <span>技术参数对照表还有 {pendingTech} 条数值项待补实际响应值，导出前建议核对。</span>
          <Link className="button ghost small" to={`/tenders/${tender?.id}/check?tab=tech`}>
            去技术参数页处理 →
          </Link>
        </div>
      )}

      <section className="panel export-panel">
        <header className="panel-head">
          <div>
            <h2>导出成品</h2>
            <p className="muted small">
              {canExport
                ? "定稿后可导出 docx、自查表；导出历史与页码核对结果都集中在这里。"
                : "存在阻断问题，先到检查页修完再导出。"}
            </p>
          </div>
          <div className="export-actions">
            <label className="check-inline">
              <input type="checkbox" checked={toc} onChange={(e) => setToc(e.target.checked)} />
              写入目录页码（慢）
            </label>
            <label className="check-inline">
              <input type="checkbox" checked={verify} onChange={(e) => setVerify(e.target.checked)} />
              核对页码（慢）
            </label>
            <label className="check-inline">
              <input type="checkbox" checked={checklist} onChange={(e) => setChecklist(e.target.checked)} />
              附带待填清单附录（内部）
            </label>
            <button
              className={`button ${canExport ? "primary" : "disabled"}`}
              disabled={!canExport || exporting}
              onClick={startExport}
              title={canExport ? "导出在后台跑，完成后再点『下载成品』" : "有阻断问题，先修完再导出"}
            >
              {exporting ? `导出中 ${exportJob?.progress ?? 0}%` : "导出 docx"}
            </button>
            {exporting ? (
              <button className="button ghost small" onClick={cancelExport}>
                {exportRunning ? "停止（当前步骤结束后生效）" : "取消排队"}
              </button>
            ) : null}
            {tender?.last_export && !exporting ? (
              <a
                className="button ghost"
                href={id ? api.exportDownloadUrl(id) : undefined}
                title={`最近一次导出：${tender.last_export.at || ""}`}
              >
                下载成品
              </a>
            ) : null}
            <a
              className="button ghost"
              href={id ? api.checkReportUrl(id) : undefined}
              title="导出检查结论 docx：三态统计、必须修、无法核验、待填清单"
            >
              导出自查表
            </a>
          </div>
        </header>

        {tender?.last_export?.at ? (
          <p className="muted small export-last">
            最近一次导出：{tender.last_export.at.slice(0, 16).replace("T", " ")}
            {tender.last_export.file ? ` · ${tender.last_export.file}` : ""}
          </p>
        ) : null}

        <div className="export-template-row tpl-picker-row">
          <div className="tpl-picker-info">
            <strong>公司模板</strong>
            <span className="muted small">
              当前使用 <b>{tender?.template_name || "内置版式"}</b>
              {tender?.bid_mode === "dark" ? " · 暗标模式" : " · 明标模式"}
              {tender?.template_reason ? ` · ${tender.template_reason}` : ""}
            </span>
          </div>
          <div className="export-actions">
            <select
              className="tpl-select"
              aria-label="选择项目模板"
              value={tender?.template_selected || "auto"}
              disabled={templateBusy || !tender}
              onChange={(e) => void changeTemplate(e.target.value)}
            >
              <option value="auto">自动推荐（按项目模式匹配模板）</option>
              <option value="builtin">内置版式</option>
              {tender?.template_selected &&
              tender.template_selected !== "auto" &&
              tender.template_selected !== "builtin" &&
              !templates.some((t) => t.id === tender.template_selected) ? (
                <option value={tender.template_selected}>已删除的模板（{tender.template_name}）</option>
              ) : null}
              {templates.map((t) => {
                const blocked = tender?.bid_mode === "dark" && t.bid_mode === "open";
                return (
                  <option key={t.id} value={t.id} disabled={blocked}>
                    {t.name}（{MODE_LABEL[t.bid_mode]}
                    {t.is_default ? " · 默认" : ""}
                    {blocked ? " · 暗标不可用" : ""}）
                  </option>
                );
              })}
            </select>
            <Link className="button ghost small" to="/templates">
              管理模板
            </Link>
          </div>
        </div>

        {history.length > 0 ? (
          <details className="export-history" open>
            <summary className="muted small">导出历史（最近 {history.length} 份）</summary>
            <ul>
              {history.map((h) => (
                <li key={h.file}>
                  <span className="mono small">{h.at || "—"}</span>
                  {h.file && h.file === tender?.last_export?.file ? (
                    <span className="tag-new">最新</span>
                  ) : null}
                  <span className="muted small">
                    {h.verify ? "已核对页码" : "未核对页码"} ·{" "}
                    {Math.max(1, Math.round((h.size || 0) / 1024))} KB
                  </span>
                  <a className="small" href={id && h.file ? api.exportDownloadUrl(id, h.file) : undefined}>
                    下载
                  </a>
                  <button
                    className="link small"
                    disabled={deleting}
                    onClick={() => h.file && void deleteHistoryItem(h.file)}
                  >
                    删除
                  </button>
                </li>
              ))}
            </ul>
            {history.length > 1 ? (
              <button className="link small" disabled={deleting} onClick={() => void pruneHistory()}>
                清理旧版（保留最新一份）
              </button>
            ) : null}
          </details>
        ) : (
          <p className="empty">还没有导出记录。</p>
        )}
      </section>
    </div>
  );
}