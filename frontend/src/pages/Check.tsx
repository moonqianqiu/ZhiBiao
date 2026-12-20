import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  api,
  type AnonymityReport,
  type ExportRecord,
  type FillApplyItem,
  type FillResult,
  type FillSuggestion,
  type Issue,
  type IssueReport,
  type Placeholder,
  type Section,
  type TechParamItem,
} from "../api";
import AnonymityPanel from "../components/AnonymityPanel";
import Donut from "../components/Donut";
import FillPreviewModal from "../components/FillPreviewModal";
import { IconAlert, IconCheck, IconHelp, IconShield } from "../components/Icons";
import PlaceholderWorkbench from "../components/PlaceholderWorkbench";
import ReviewPanel from "../components/ReviewPanel";
import SourcePageLink from "../components/SourcePageLink";
import TenderHeader from "../components/TenderHeader";
import { STATE_TEXT } from "../format";
import { useJob } from "../useJob";
import { useTender } from "../useTender";

type Filter = "all" | "must_fix" | "unverifiable" | "pass";
type CheckTab = "issues" | "review" | "todo" | "quote" | "tech" | "export";

const CHECK_TABS: Array<{ key: CheckTab; label: string }> = [
  { key: "issues", label: "问题清单" },
  { key: "review", label: "AI 审查" },
  { key: "todo", label: "待填项" },
  { key: "quote", label: "报价核对" },
  { key: "tech", label: "技术参数" },
  { key: "export", label: "导出" },
];

function isCheckTab(value: string | null): value is CheckTab {
  return CHECK_TABS.some((t) => t.key === value);
}

const RULE_FAMILIES: Array<{ name: string; from: number; to: number }> = [
  { name: "完整性", from: 1, to: 3 },
  { name: "一致性", from: 4, to: 8 },
  { name: "资格", from: 9, to: 11 },
  { name: "响应", from: 12, to: 14 },
  { name: "报价", from: 15, to: 17 },
  { name: "格式", from: 18, to: 21 },
  { name: "文本", from: 22, to: 24 },
];

function ruleNumber(ruleId: string) {
  const n = Number(ruleId.replace(/\D/g, ""));
  return Number.isFinite(n) ? n : 0;
}

export default function Check() {
  const { id } = useParams();
  const { tender, reload } = useTender(id);
  const [query, setQuery] = useSearchParams();
  const tabParam = query.get("tab");
  const [tab, setTab] = useState<CheckTab>(isCheckTab(tabParam) ? tabParam : "issues");
  useEffect(() => {
    if (isCheckTab(tabParam)) setTab(tabParam);
  }, [tabParam]);

  function selectTab(next: CheckTab) {
    setTab(next);
    const params = new URLSearchParams(query);
    if (next === "issues") params.delete("tab");
    else params.set("tab", next);
    setQuery(params, { replace: true });
  }

  const [report, setReport] = useState<IssueReport | null>(null);
  const [anon, setAnon] = useState<AnonymityReport | null>(null);
  const [anonLoading, setAnonLoading] = useState(false);
  const [todos, setTodos] = useState<Placeholder[]>([]);
  const [todoTotal, setTodoTotal] = useState(0);
  const [filter, setFilter] = useState<Filter>("all");
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [filling, setFilling] = useState(false);
  const [applyingFill, setApplyingFill] = useState(false);
  const [fillPreview, setFillPreview] = useState<FillSuggestion[]>([]);
  const [previewReady, setPreviewReady] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [toc, setToc] = useState(false);
  const [verify, setVerify] = useState(false);
  const [quoteTotal, setQuoteTotal] = useState("");
  const [quoteItems, setQuoteItems] = useState("");
  const [savingQuote, setSavingQuote] = useState(false);
  const [tech, setTech] = useState<TechParamItem[]>([]);
  const [savingTech, setSavingTech] = useState(false);
  const [sections, setSections] = useState<Section[]>([]);
  const [exportJobId, setExportJobId] = useState<string | null>(null);
  const [uploadingTemplate, setUploadingTemplate] = useState(false);
  const [history, setHistory] = useState<ExportRecord[]>([]);
  const [deleting, setDeleting] = useState(false);
  const templateInput = useRef<HTMLInputElement | null>(null);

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
    refreshAfterFill();
  });
  const exporting = !!exportJobId;
  const exportRunning = exportJob?.status === "running";

  async function startExport() {
    if (!id || exporting) return;
    setError(null);
    setNote(null);
    try {
      const job = await api.exportJob(id, toc, verify);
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

  async function uploadTemplate(files: FileList | null) {
    if (!id || !files || files.length === 0) return;
    setError(null);
    setNote(null);
    setUploadingTemplate(true);
    try {
      await api.uploadTemplate(id, files[0]);
      setNote("模板已保存；之后每次导出都会沿用它的样式。");
      await reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploadingTemplate(false);
      if (templateInput.current) templateInput.current.value = "";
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
      await refreshAfterFill();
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
      await refreshAfterFill();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDeleting(false);
    }
  }

  async function removeTemplate() {
    if (!id) return;
    setError(null);
    setUploadingTemplate(true);
    try {
      await api.deleteTemplate(id);
      setNote("已移除公司模板，导出回到内置版式。");
      await reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploadingTemplate(false);
    }
  }

  useEffect(() => {
    if (!id) return;
    api
      .quote(id)
      .then((q) => {
        setQuoteTotal(q.total);
        setQuoteItems((q.items || []).join("\n"));
      })
      .catch(() => undefined);
    api
      .techParams(id)
      .then((t) => setTech(t.items || []))
      .catch(() => undefined);
    api
      .exportHistory(id)
      .then((h) => setHistory(h.items || []))
      .catch(() => undefined);
    api
      .sections(id)
      .then((rows) => setSections(rows))
      .catch(() => undefined);
  }, [id]);

  // 位置清单里只存 section_id，章节号与标题在页面上换成“第 8 章《授权委托书》”
  const secLabel = (sectionId: number | null) => {
    if (!sectionId) return "未定位";
    const s = sections.find((x) => x.id === sectionId);
    return s ? `第 ${s.seq} 章《${s.title}》` : `章节 #${sectionId}`;
  };

  async function loadAnonymity() {
    if (!id) return;
    setAnonLoading(true);
    try {
      setAnon(await api.anonymity(id));
    } catch (e) {
      setAnon({
        items: [],
        duplicates: [],
        stats: { high: 0, medium: 0, low: 0, pass: 0, duplicate_groups: 0, paragraphs: 0, truncated: false },
        meta: {},
        error: (e as Error).message,
      });
    } finally {
      setAnonLoading(false);
    }
  }

  async function refreshAfterFill(): Promise<number> {
    if (!id) return 0;
    const [nextReport, nextTodos, nextHistory, preview] = await Promise.all([
      api.issues(id),
      api.placeholders(id),
      api.exportHistory(id),
      api
        .autofill(id, true, false)
        .catch((): FillResult => ({ items: [], applied: 0, sections: 0 })),
    ]);
    setReport(nextReport);
    setTodos(nextTodos.items);
    setTodoTotal(nextTodos.total);
    setHistory(nextHistory.items || []);
    setFillPreview(preview.items);
    setPreviewReady(true);
    reload();
    void loadAnonymity();
    return nextTodos.total;
  }

  useEffect(() => {
    if (!id) return;
    setPreviewReady(false);
    setFillPreview([]);
    api
      .issues(id)
      .then(setReport)
      .catch((e) => setError((e as Error).message));
    api
      .placeholders(id)
      .then((r) => {
        setTodos(r.items);
        setTodoTotal(r.total);
      })
      .catch(() => {
        setTodos([]);
        setTodoTotal(0);
      });
    api
      .autofill(id, true, false)
      .then((p) => {
        setFillPreview(p.items);
        setPreviewReady(true);
      })
      .catch(() => {
        setFillPreview([]);
        setPreviewReady(true);
      });
    void loadAnonymity();
  }, [id]);

  const stats = report?.stats;
  const items = report?.items ?? [];
  const filtered = items.filter((i: Issue) => filter === "all" || i.state === filter);
  const canExport = !!tender?.can_export || !!stats?.can_export;
  const passN = stats?.pass_ ?? 0;
  const mustN = stats?.must_fix ?? 0;
  const unvN = stats?.unverifiable ?? 0;
  const ruleTotal = stats?.total ?? passN + mustN + unvN;
  const familyRows = RULE_FAMILIES.map((f) => {
    const rows = items.filter((i) => {
      const n = ruleNumber(i.rule_id);
      return n >= f.from && n <= f.to;
    });
    return {
      ...f,
      total: rows.length,
      pass: rows.filter((r) => r.state === "pass").length,
      must: rows.filter((r) => r.state === "must_fix").length,
      unv: rows.filter((r) => r.state === "unverifiable").length,
    };
  });

  async function saveQuote() {
    if (!id) return;
    setSavingQuote(true);
    setError(null);
    setNote(null);
    try {
      const items = quoteItems
        .split("\n")
        .map((x) => x.trim())
        .filter(Boolean);
      await api.saveQuote(id, quoteTotal.trim(), items);
      setNote("报价已保存，R15 限价与 R16 分项合计已重算。");
      const [nextReport, nextTodos] = await Promise.all([api.issues(id), api.placeholders(id)]);
      setReport(nextReport);
      setTodos(nextTodos.items);
      setTodoTotal(nextTodos.total);
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSavingQuote(false);
    }
  }

  function patchTech(index: number, key: keyof TechParamItem, value: string) {
    setTech((rows) => rows.map((row, i) => (i === index ? { ...row, [key]: value } : row)));
  }

  async function saveTech() {
    if (!id) return;
    setSavingTech(true);
    setError(null);
    setNote(null);
    try {
      await api.saveTechParams(
        id,
        tech.filter((x) => x.item.trim()),
      );
      setNote("技术参数对照已保存，R12 负偏离检查已重算。");
      const [nextReport, nextTodos] = await Promise.all([api.issues(id), api.placeholders(id)]);
      setReport(nextReport);
      setTodos(nextTodos.items);
      setTodoTotal(nextTodos.total);
      reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSavingTech(false);
    }
  }

  async function openFillPreview() {
    if (!id) return;
    setFilling(true);
    setError(null);
    setNote(null);
    try {
      const preview = await api.autofill(id, true, false);
      setFillPreview(preview.items);
      setPreviewReady(true);
      setPreviewOpen(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setFilling(false);
    }
  }

  async function applyFillSelection(items: Array<{ suggestion: FillSuggestion; value: string }>) {
    if (!id || items.length === 0) return;
    setApplyingFill(true);
    setError(null);
    setNote(null);
    try {
      const payload: FillApplyItem[] = items.map(({ suggestion: s, value }) => ({
        section_id: s.section_id,
        block_index: s.block_index,
        row: s.row,
        col: s.col,
        pattern: s.pattern,
        occurrence: s.occurrence,
        offset: s.offset,
        value,
      }));
      const result = await api.autofillSelected(id, payload);
      setPreviewOpen(false);
      const remaining = await refreshAfterFill();
      setNote(`已回填 ${result.applied} 处，覆盖 ${result.sections} 章；待填清单还剩 ${remaining} 个空位。`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setApplyingFill(false);
    }
  }

  const slotTotal = Math.max(todoTotal, todos.length);
  const previewHigh = fillPreview.filter((s) => s.confidence === "high").length;
  const previewMedium = fillPreview.filter((s) => s.confidence === "medium").length;
  const previewLow = fillPreview.filter((s) => s.confidence === "low").length;
  const previewManual = Math.max(slotTotal - fillPreview.length, 0);
  const barPct = (n: number) => `${slotTotal > 0 ? Math.min(100, (n / slotTotal) * 100) : 0}%`;

  return (
    <div className="page">
      <TenderHeader tender={tender} active="check" />

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <div className="stat-row">
        <div className="stat">
          <div className="stat-top">
            <span>通过</span>
            <span className="stat-ico ok">
              <IconCheck width={16} height={16} />
            </span>
          </div>
          <strong className="ok-text">{stats?.pass_ ?? "—"}</strong>
          <small>规则未发现问题</small>
        </div>
        <div className="stat">
          <div className="stat-top">
            <span>必须修</span>
            <span className="stat-ico bad">
              <IconAlert width={16} height={16} />
            </span>
          </div>
          <strong className="bad-text">{stats?.must_fix ?? "—"}</strong>
          <small>建议导出前处理</small>
        </div>
        <div className="stat">
          <div className="stat-top">
            <span>无法核验</span>
            <span className="stat-ico warn">
              <IconHelp width={16} height={16} />
            </span>
          </div>
          <strong className="warn-text">{stats?.unverifiable ?? "—"}</strong>
          <small>缺少足够信息</small>
        </div>
        <div className="stat">
          <div className="stat-top">
            <span>交付闸门</span>
            <span className={`stat-ico ${canExport ? "ok" : "bad"}`}>
              <IconShield width={16} height={16} />
            </span>
          </div>
          <strong className={canExport ? "ok-text" : "bad-text"}>
            {canExport ? "允许导出" : "禁止导出"}
          </strong>
          <small>
            {canExport
              ? stats?.must_fix
                ? `没有 blocker，但还有 ${stats.must_fix} 条必须修建议处理`
                : "没有 blocker 级问题"
              : "存在 blocker，先修再导"}
          </small>
        </div>
      </div>

      <nav className="subtab-bar" aria-label="检查与导出分区">
        {CHECK_TABS.map((t) => {
          const badge =
            t.key === "issues"
              ? mustN > 0
                ? mustN
                : items.length
              : t.key === "todo"
                ? slotTotal
                : t.key === "tech"
                  ? tech.length
                  : null;
          return (
            <button
              key={t.key}
              type="button"
              className={`subtab${tab === t.key ? " active" : ""}`}
              onClick={() => selectTab(t.key)}
            >
              {t.label}
              {badge !== null && badge > 0 && <span>{badge}</span>}
            </button>
          );
        })}
      </nav>

      {tab === "issues" && (
        <>
      <section className="panel check-overview">
        <div className="co-left">
          <Donut
            size={120}
            thickness={12}
            center={String(ruleTotal)}
            sub="条规则"
            segments={[
              { value: passN, color: "#12805c" },
              { value: mustN, color: "#c0392b" },
              { value: unvN, color: "#b45309" },
            ]}
          />
          <div className="co-legend">
            <h3>检查总览</h3>
            <div className="legend-list">
              <span><i className="dot ok" /> 通过 <b>{passN}</b></span>
              <span><i className="dot bad" /> 必须修 <b>{mustN}</b></span>
              <span><i className="dot warn" /> 无法核验 <b>{unvN}</b></span>
            </div>
          </div>
        </div>
        <div className="co-families">
          <h4>规则族分布</h4>
          {familyRows.map((f) => (
            <div className="family-row" key={f.name}>
              <span className="family-name">{f.name}</span>
              <div className="kind-bar">
                {f.pass > 0 && (
                  <span className="seg pass" style={{ width: `${(f.pass / Math.max(f.total, 1)) * 100}%` }} />
                )}
                {f.must > 0 && (
                  <span className="seg must" style={{ width: `${(f.must / Math.max(f.total, 1)) * 100}%` }} />
                )}
                {f.unv > 0 && (
                  <span className="seg unv" style={{ width: `${(f.unv / Math.max(f.total, 1)) * 100}%` }} />
                )}
              </div>
              <span className="family-count">
                {f.must > 0 ? <em className="bad-text">{f.must} 修</em> : null}
                {f.unv > 0 ? <em className="warn-text">{f.unv} 待核</em> : null}
                {f.must === 0 && f.unv === 0 ? <em className="ok-text">{f.pass} 通过</em> : null}
              </span>
            </div>
          ))}
        </div>
      </section>

      <AnonymityPanel report={anon} loading={anonLoading} onRescan={() => void loadAnonymity()} />

      <section className="panel">
        <header className="panel-head">
          <div className="segmented">
            {(
              [
                ["all", "全部", items.length],
                ["must_fix", "必须修", stats?.must_fix ?? 0],
                ["unverifiable", "无法核验", stats?.unverifiable ?? 0],
                ["pass", "通过", stats?.pass_ ?? 0],
              ] as [Filter, string, number][]
            ).map(([key, label, count]) => (
              <button key={key} className={filter === key ? "on" : ""} onClick={() => setFilter(key)}>
                {label} <span>{count}</span>
              </button>
            ))}
          </div>
          <span className="muted small">{filtered.length} 条结果</span>
        </header>

        {filtered.length === 0 ? (
          <p className="empty">这个分组下没有条目。</p>
        ) : (
          <table className="table issues">
            <thead>
              <tr>
                <th style={{ width: 70 }}>规则</th>
                <th style={{ width: 90 }}>结论</th>
                <th>问题</th>
                <th style={{ width: 300 }}>建议 / 原因</th>
                <th className="num" style={{ width: 60 }}>
                  页码
                </th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((i) => (
                <tr key={i.id} className={i.state}>
                  <td className="mono">{i.rule_id}</td>
                  <td>
                    <span className={`badge ${i.state === "pass" ? "ok" : i.state === "must_fix" ? "bad" : "warn"}`}>
                      {STATE_TEXT[i.state] ?? i.state}
                    </span>
                  </td>
                  <td>
                    {i.message}
                    {i.locations && i.locations.length > 0 ? (
                      <details className="issue-locs">
                        <summary>{i.locations.length} 处位置</summary>
                        <ul>
                          {i.locations.map((loc, k) => (
                            <li key={`${loc.section_id}-${k}`}>
                              <div className="loc-head">
                                <span className="small">{secLabel(loc.section_id)}</span>
                                {id && loc.section_id ? (
                                  <Link className="small" to={`/tenders/${id}/outline?section=${loc.section_id}`}>
                                    去这一章
                                  </Link>
                                ) : null}
                              </div>
                              {loc.hint ? (
                                <div className="muted small loc-hint" title={loc.hint}>
                                  {loc.hint}
                                </div>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      </details>
                    ) : null}
                  </td>
                  <td className="muted pre">{i.suggestion || i.reason || "—"}</td>
                  <td className="num muted">
                    {id ? <SourcePageLink tenderId={id} page={i.page} quote={i.message} /> : (i.page ?? "—")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
        </>
      )}

      {tab === "review" && id && <ReviewPanel tenderId={id} sections={sections} />}

      {tab === "todo" && (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>待填清单</h2>
              <p className="muted small">
                {todos.length ? `还有 ${todos.length} 个空位待填。` : "没有扫描到占位符。"}
              </p>
            </div>
            {id && todos.length > 0 && (
              <div className="export-actions">
                <button className="primary" disabled={filling} onClick={() => void openFillPreview()}>
                  {filling ? "分析中…" : previewHigh > 0 ? `预览并回填（${previewHigh}）` : "预览并回填"}
                </button>
              </div>
            )}
          </header>
          {id && todos.length > 0 && (
            <div className="fill-coverage-card">
              <div className="fc-head">
                <div>
                  <strong>自动回填覆盖率</strong>
                  <span className="muted small">按投标人资料与台账自动匹配</span>
                </div>
                <div className="fc-score">
                  {previewReady ? (
                    <>
                      <strong>{previewHigh}</strong>
                      <span>
                        {" "}
                        / {slotTotal} 处高置信可填
                      </span>
                    </>
                  ) : (
                    <span className="muted small">正在分析可回填项…</span>
                  )}
                </div>
              </div>
              {previewReady && (
                <>
                  <div className="fc-bar" aria-hidden="true">
                    {previewHigh > 0 && <span className="seg high" style={{ width: barPct(previewHigh) }} />}
                    {previewMedium > 0 && (
                      <span className="seg medium" style={{ width: barPct(previewMedium) }} />
                    )}
                    {previewLow > 0 && <span className="seg low" style={{ width: barPct(previewLow) }} />}
                    {previewManual > 0 && (
                      <span className="seg manual" style={{ width: barPct(previewManual) }} />
                    )}
                  </div>
                  <div className="fc-legend">
                    <span><i className="dot high" /> 高置信 <b>{previewHigh}</b></span>
                    <span><i className="dot medium" /> 中置信 <b>{previewMedium}</b></span>
                    <span><i className="dot low" /> 低置信 <b>{previewLow}</b></span>
                    <span><i className="dot manual" /> 需人工 <b>{previewManual}</b></span>
                    <em>覆盖率 {slotTotal > 0 ? Math.round((previewHigh / slotTotal) * 100) : 0}%</em>
                  </div>
                </>
              )}
            </div>
          )}
          {id && (
            <PlaceholderWorkbench
              tenderId={id}
              todos={todos}
              total={todoTotal}
              onRefresh={async () => {
                await refreshAfterFill();
              }}
              onNote={setNote}
            />
          )}
        </section>
      )}

      {tab === "quote" && (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>报价核对</h2>
              <p className="muted small">用于判定 R15 / R16。</p>
            </div>
            <button className="primary" disabled={savingQuote} onClick={() => void saveQuote()}>
              {savingQuote ? "保存中…" : "保存并重算"}
            </button>
          </header>
          <div className="quote-form">
            <label>
              <span>投标总价</span>
              <input
                value={quoteTotal}
                placeholder="如 2980000 或 298 万元"
                onChange={(e) => setQuoteTotal(e.target.value)}
              />
            </label>
            <label className="grow">
              <span>分项报价（每行一项，可写“名称 金额”）</span>
              <textarea
                rows={3}
                value={quoteItems}
                placeholder={"如：\n活动执行费 1200000\n物资采购费 1780000"}
                onChange={(e) => setQuoteItems(e.target.value)}
              />
            </label>
          </div>
        </section>
      )}

      {tab === "tech" && (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>技术参数对照</h2>
              <p className="muted small">有负偏离时 R12 报必须修。</p>
            </div>
            <div className="export-actions">
              <button
                className="ghost"
                onClick={() =>
                  setTech((rows) => [
                    ...rows,
                    { item: "", required: "", offered: "", deviation: "none" },
                  ])
                }
              >
                添加参数
              </button>
              <button className="primary" disabled={savingTech} onClick={() => void saveTech()}>
                {savingTech ? "保存中…" : "保存并重算"}
              </button>
            </div>
          </header>
          {tech.length === 0 ? (
            <p className="empty">还没有技术参数对照，点「添加参数」录入。</p>
          ) : (
            <table className="table tech-table">
              <thead>
                <tr>
                  <th>参数项</th>
                  <th>招标要求</th>
                  <th>投标响应</th>
                  <th style={{ width: 130 }}>偏离结论</th>
                  <th style={{ width: 78 }} />
                </tr>
              </thead>
              <tbody>
                {tech.map((row, index) => (
                  <tr key={index}>
                    <td>
                      <input
                        value={row.item}
                        placeholder="如：供水管材"
                        onChange={(e) => patchTech(index, "item", e.target.value)}
                      />
                    </td>
                    <td>
                      <input
                        value={row.required}
                        placeholder="招标文件要求值"
                        onChange={(e) => patchTech(index, "required", e.target.value)}
                      />
                    </td>
                    <td>
                      <input
                        value={row.offered}
                        placeholder="投标响应值"
                        onChange={(e) => patchTech(index, "offered", e.target.value)}
                      />
                    </td>
                    <td>
                      <select
                        value={row.deviation}
                        onChange={(e) => patchTech(index, "deviation", e.target.value)}
                      >
                        <option value="none">无偏离</option>
                        <option value="positive">正偏离</option>
                        <option value="negative">负偏离</option>
                        <option value="unknown">待核</option>
                      </select>
                    </td>
                    <td>
                      <button
                        className="ghost small"
                        onClick={() => setTech((rows) => rows.filter((_, i) => i !== index))}
                      >
                        删除
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}

      {tab === "export" && (
        <section className="panel export-panel">
          <header className="panel-head">
            <div>
              <h2>导出成品</h2>
              <p className="muted small">
                {canExport ? "可导出 docx，导出完成后在此下载。" : "存在阻断问题，先修完再导出。"}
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
              <button
                className={`button ${canExport ? "primary" : "disabled"}`}
                disabled={!canExport || exporting}
                onClick={startExport}
                title={canExport ? "导出在后台跑，完成后再点『下载成品』" : "有 blocker，先修完再导出"}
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

          <div className="export-template-row">
            <div>
              <strong>公司模板</strong>
              <span className="muted small">
                {tender?.has_template ? "当前导出沿用公司模板样式" : "未上传时使用内置版式"}
              </span>
            </div>
            <div className="export-actions">
              <input
                ref={templateInput}
                type="file"
                accept=".docx"
                hidden
                onChange={(e) => void uploadTemplate(e.target.files)}
              />
              <button
                className="ghost small"
                disabled={uploadingTemplate}
                onClick={() => templateInput.current?.click()}
              >
                {uploadingTemplate ? "处理中…" : tender?.has_template ? "更换模板" : "上传公司模板"}
              </button>
              {tender?.has_template ? (
                <button
                  className="ghost small"
                  disabled={uploadingTemplate}
                  onClick={() => void removeTemplate()}
                >
                  移除
                </button>
              ) : null}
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
      )}

      <FillPreviewModal
        open={previewOpen}
        suggestions={fillPreview}
        total={slotTotal}
        busy={applyingFill}
        error={previewOpen ? error : null}
        onClose={() => {
          if (applyingFill) return;
          setPreviewOpen(false);
          setError(null);
        }}
        onApply={applyFillSelection}
      />
    </div>
  );
}
