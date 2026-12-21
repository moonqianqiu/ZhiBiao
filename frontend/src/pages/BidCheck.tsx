import { useEffect, useRef, useState } from "react";
import { api, type AnonymityReport, type BidDoc, type BidDocIssue, type Tender } from "../api";
import AnonymityPanel from "../components/AnonymityPanel";
import DuplicatePanel from "../components/DuplicatePanel";
import Donut from "../components/Donut";
import { STATE_TEXT, fmtTime } from "../format";
import { useRole } from "../auth";

type Filter = "all" | "must_fix" | "unverifiable";

const TONE: Record<string, string> = { pass: "ok", must_fix: "bad", unverifiable: "warn" };

export default function BidCheck({ embedded = false }: { embedded?: boolean } = {}) {
  const { isViewer } = useRole();
  const [docs, setDocs] = useState<BidDoc[]>([]);
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [tenderId, setTenderId] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [semanticReady, setSemanticReady] = useState(false);
  const [semanticReason, setSemanticReason] = useState("");
  const [allowAi, setAllowAi] = useState(false);
  const [anonOverride, setAnonOverride] = useState<{ docId: string; report: AnonymityReport } | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  async function load() {
    try {
      const [list, ts] = await Promise.all([api.bidDocs(), api.list()]);
      setDocs(list);
      setTenders(ts);
      setActive((prev) => prev ?? list[0]?.id ?? null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    void load();
    api
      .bidCheckCapabilities()
      .then((c) => {
        setSemanticReady(c.semantic);
        setSemanticReason(c.reason);
      })
      .catch(() => setSemanticReady(false));
  }, []);

  async function upload(file?: File | null) {
    if (!file) return;
    if (!file.name.toLowerCase().endsWith(".docx")) {
      setError("只支持 .docx");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const doc = await api.uploadBidDoc(file, tenderId || undefined, allowAi);
      setDocs((prev) => [doc, ...prev]);
      setActive(doc.id);
      setFilter("all");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  async function remove(doc: BidDoc) {
    if (!window.confirm(`删除「${doc.filename}」这份体检记录？\n只删结论，不动你磁盘上的原文件。`)) {
      return;
    }
    try {
      await api.deleteBidDoc(doc.id);
      const rest = docs.filter((d) => d.id !== doc.id);
      setDocs(rest);
      setActive((prev) => (prev === doc.id ? (rest[0]?.id ?? null) : prev));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const current = docs.find((d) => d.id === active) ?? null;
  const baseAnon = current && current.stats.anonymity ? (current.stats.anonymity as AnonymityReport) : null;
  const anonReport = baseAnon && anonOverride && anonOverride.docId === current?.id ? anonOverride.report : baseAnon;
  const updateAnonReport = (next: AnonymityReport) => {
    if (current) setAnonOverride({ docId: current.id, report: next });
  };
  const issues = current ? filterIssues(current.issues, filter) : [];

  return (
    <div className={embedded ? "generate-embedded" : "page"}>
      {embedded ? (
        <p className="generate-note">
          上传一份已有的 .docx 标书（如他方草稿或历史版本），按同一套 24 条规则检查，并可选择一个招标项目对照台账；检查结果会定位到页码与红章。
        </p>
      ) : (
        <section className="page-intro">
          <p className="eyebrow">合规体检 · 24 条规则 · 页码与红章定位</p>
          <h1>标书体检</h1>
        </section>
      )}

      <section className="panel">
        <div
          className={`dropzone ${dragging ? "dragging" : ""}`}
          onClick={() => !busy && inputRef.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            void upload(e.dataTransfer.files?.[0]);
          }}
        >
          <input
            ref={inputRef}
            type="file"
            accept=".docx"
            hidden
            onChange={(e) => void upload(e.target.files?.[0])}
          />
          <strong>{busy ? "正在体检：解析 + 渲染页码，约 20 秒…" : "拖一份 .docx 到这里，或点击选择"}</strong>
        </div>
        <div className="inline-row">
          <label>
            对照招标文件
            <select value={tenderId} onChange={(e) => setTenderId(e.target.value)} disabled={busy}>
              <option value="">不关联（只查文档自身）</option>
              {tenders.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.filename}
                </option>
              ))}
            </select>
          </label>
        </div>
        {semanticReady && (
          <div className="inline-row">
            <label>
              <input
                type="checkbox"
                checked={allowAi}
                onChange={(e) => setAllowAi(e.target.checked)}
                disabled={busy}
              />
              把评分项与章节正文发到第三方做语义匹配（api.siliconflow.cn）
            </label>
          </div>
        )}
        {!semanticReady && semanticReason && (
          <p className="muted">语义匹配不可用：{semanticReason}</p>
        )}
      </section>

      {isViewer && (
        <div className="alert info">只读访客：可上传标书做体检并查看已有记录与问题清单，不能删除记录或修改问题状态。</div>
      )}

      {error && <div className="alert bad">{error}</div>}

      {docs.length === 0 ? (
        <p className="empty">{isViewer ? "还没有体检记录。拖一份 .docx 到上方开始体检，或等管理员/编辑者上传后再查看。" : "还没有体检记录。"}</p>
      ) : (
        <>
          <section className="panel">
            <header className="panel-head">
              <h2>体检记录</h2>
            </header>
            <table className="table">
              <thead>
                <tr>
                  <th>文件</th>
                  <th className="num">章节</th>
                  <th className="num">字数</th>
                  <th className="num">通过</th>
                  <th className="num">必须修</th>
                  <th className="num">无法核验</th>
                  <th>时间</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {docs.map((d) => (
                  <tr
                    key={d.id}
                    className={`clickable${d.id === active ? " active" : ""}`}
                    onClick={() => setActive(d.id)}
                  >
                    <td>
                      {d.filename}
                      {d.tender_id ? <span className="tag quoted">已对照</span> : null}
                    </td>
                    <td className="num">{d.sections}</td>
                    <td className="num">{d.chars}</td>
                    <td className="num ok-text">{Number(d.stats.pass ?? 0)}</td>
                    <td className="num bad-text">{Number(d.stats.must_fix ?? 0)}</td>
                    <td className="num warn-text">{Number(d.stats.unverifiable ?? 0)}</td>
                    <td className="muted">{fmtTime(d.created_at)}</td>
                    <td>
                      {!isViewer && (
                        <button
                          className="ghost"
                          onClick={(e) => {
                            e.stopPropagation();
                            void remove(d);
                          }}
                        >
                          删除
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          {current && (
            <section className="panel">
              <header className="panel-head">
                <h2>{current.filename}</h2>
                <div className="segmented">
                  {(["all", "must_fix", "unverifiable"] as Filter[]).map((f) => (
                    <button key={f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>
                      {f === "all" ? "全部" : STATE_TEXT[f]}
                      <span>
                        {f === "all"
                          ? current.issues.length
                          : current.issues.filter((i) => i.state === f).length}
                      </span>
                    </button>
                  ))}
                </div>
              </header>
              <div className="bid-overview">
                <Donut
                  size={108}
                  thickness={11}
                  center={String(Number(current.stats.pass ?? 0) + Number(current.stats.must_fix ?? 0) + Number(current.stats.unverifiable ?? 0))}
                  sub="条规则"
                  segments={[
                    { value: Number(current.stats.pass ?? 0), color: "#12805c" },
                    { value: Number(current.stats.must_fix ?? 0), color: "#c0392b" },
                    { value: Number(current.stats.unverifiable ?? 0), color: "#b45309" },
                  ]}
                />
                <div className="bid-overview-cards">
                  <div className="mini-card ok">
                    <small>通过</small>
                    <strong>{Number(current.stats.pass ?? 0)}</strong>
                  </div>
                  <div className="mini-card bad">
                    <small>必须修</small>
                    <strong>{Number(current.stats.must_fix ?? 0)}</strong>
                  </div>
                  <div className="mini-card warn">
                    <small>无法核验</small>
                    <strong>{Number(current.stats.unverifiable ?? 0)}</strong>
                  </div>
                  <div className="mini-card">
                    <small>章节 / 字数</small>
                    <strong>
                      {current.sections} <em>/ {current.chars.toLocaleString()}</em>
                    </strong>
                  </div>
                </div>
              </div>
              <p className="muted">
                {current.sections} 章 · {current.chars} 字 ·{" "}
                {current.stats.by_style ? "按标题样式切章" : "按编号行切章"} ·{" "}
                {current.tender_id ? "已对照招标文件" : "未关联招标文件，部分规则因此无法判定"}
                {pageLine(current)}
                {semanticLine(current)}
                {sealLine(current)}
                {emptyTitles(current).length > 0 && (
                  <>
                    {" · "}
                    <span className="warn-text">
                      其中 {emptyTitles(current).length} 章只有标题（
                      {emptyTitles(current).slice(0, 3).join("、")}
                      {emptyTitles(current).length > 3 ? " 等" : ""}）
                    </span>
                  </>
                )}
              </p>
              <table className="table issues">
                <thead>
                  <tr>
                    <th>规则</th>
                    <th>结论</th>
                    <th>说明</th>
                    <th>怎么改</th>
                  </tr>
                </thead>
                <tbody>
                  {issues.length === 0 && (
                    <tr>
                      <td colSpan={4} className="empty">
                        这一类没有条目。
                      </td>
                    </tr>
                  )}
                  {issues.map((it, i) => (
                    <tr key={`${it.rule_id}-${i}`}>
                      <td className="mono">{it.rule_id}</td>
                      <td>
                        <span className={`badge ${TONE[it.state] ?? "warn"}`}>
                          {STATE_TEXT[it.state] ?? it.state}
                        </span>
                      </td>
                      <td>
                        {it.message}
                        {it.bid_pages && it.bid_pages.length > 0 && (
                          <span className="issue-page">
                            第 {it.bid_pages.slice(0, 3).join("、")} 页
                            {it.bid_pages.length > 3 ? `…（共 ${it.bid_pages.length} 页）` : ""}
                          </span>
                        )}
                      </td>
                      <td className="muted">{it.suggestion ?? it.reason ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}

          {current && anonReport ? (
            <>
              <AnonymityPanel
                title="暗标元数据自检（上传时已扫描）"
                report={anonReport}
                tenderId={isViewer ? undefined : current.tender_id ?? undefined}
                onReportChange={isViewer ? undefined : updateAnonReport}
              />
              <DuplicatePanel
                title="内部重复段落（上传时已扫描）"
                report={anonReport}
                tenderId={isViewer ? undefined : current.tender_id ?? undefined}
                onReportChange={isViewer ? undefined : updateAnonReport}
              />
            </>
          ) : null}
        </>
      )}
    </div>
  );
}

function filterIssues(issues: BidDocIssue[], filter: Filter): BidDocIssue[] {
  if (filter === "all") return issues;
  return issues.filter((i) => i.state === filter);
}

function emptyTitles(doc: BidDoc): string[] {
  const v = doc.stats.empty_sections;
  return Array.isArray(v) ? v : [];
}

function pageLine(doc: BidDoc): string {
  const pages = doc.stats.pages;
  if (typeof pages === "number") {
    const from = doc.stats.page_source === "footer" ? "页码取自页脚" : "按渲染页序";
    return ` · 共 ${pages} 页（${from}）`;
  }
  const note = doc.stats.page_note;
  return typeof note === "string" && note ? " · 这次没算出页码（渲染失败）" : "";
}

function semanticLine(doc: BidDoc): string {
  const v = doc.stats.r03_semantic;
  if (v === "on") return " · 评分项映射：字面 + 语义";
  if (typeof v === "string" && v.startsWith("error")) return " · 语义匹配未完成，仅按字面匹配";
  return "";
}

function sealLine(doc: BidDoc): string {
  const sections = doc.stats.sealed_sections;
  if (Array.isArray(sections) && sections.length > 0) {
    return ` · ${sections.length} 个章节检出红色印章`;
  }
  const note = doc.stats.seal_note;
  if (typeof note === "string" && note) return " · 印章识别没跑通";
  return "";
}