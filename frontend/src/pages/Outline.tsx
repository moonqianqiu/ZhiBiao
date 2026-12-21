import { useEffect, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { api, type Block, type Revision, type RunSummary, type Section } from "../api";
import { fillImageFiles, fillImageUrl, stripFillImages } from "../fillImages";
import TenderHeader from "../components/TenderHeader";
import { fmtTime, STRATEGY_TEXT } from "../format";
import { useJob } from "../useJob";
import { useTender } from "../useTender";
import RewriteModal from "./RewriteModal";

const REVISION_SOURCE: Record<string, string> = {
  manual: "手工保存",
  regenerate: "重跑本章",
  restore: "恢复版本",
  rewrite: "AI 改写",
  autofill: "自动回填",
  fill: "填入待填项",
};

function previewText(blocks: Block[]): string {
  const text = blocks
    .map((b) =>
      b.type === "text"
        ? stripFillImages(b.text)
        : b.rows.map((row) => row.map((cell) => stripFillImages(cell)).join(" | ")).join("\n"),
    )
    .join("\n");
  return text.length > 600 ? `${text.slice(0, 600)}…` : text || "（空章节）";
}

export default function Outline() {
  const { id } = useParams();
  const { tender } = useTender(id);
  const [params, setParams] = useSearchParams();
  const [sections, setSections] = useState<Section[]>([]);
  const [usage, setUsage] = useState<RunSummary | null>(null);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [flashId, setFlashId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [busySection, setBusySection] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [draft, setDraft] = useState<Block[]>([]);
  const [draftTitle, setDraftTitle] = useState("");
  const [saving, setSaving] = useState(false);
  const [historyFor, setHistoryFor] = useState<number | null>(null);
  const [revisions, setRevisions] = useState<Revision[]>([]);
  const [revLoading, setRevLoading] = useState(false);
  const [preview, setPreview] = useState<number | null>(null);
  const [rewriteTarget, setRewriteTarget] = useState<{ section: Section; blockIndex: number } | null>(
    null,
  );

  const refresh = () => {
    if (!id) return;
    void api.sections(id).then(setSections);
    void api.runs(id).then((r) => setUsage(r.summary));
  };

  const job = useJob(jobId, (done) => {
    setJobId(null);
    refresh();
    if (done.kind === "section") {
      setNote(`第 ${done.payload?.seq ?? ""} 章已重写，检查结果已重算。`);
    } else if (done.status === "cancelled") {
      setNote("已停止，本章保持原样。");
    }
  });

  useEffect(refresh, [id]);

  // 保证始终选中一章：初次加载默认第一章；重跑后章节列表变化时自动回退到第一张
  useEffect(() => {
    if (sections.length === 0) {
      setSelectedId(null);
      return;
    }
    if (selectedId === null || !sections.some((s) => s.id === selectedId)) {
      setSelectedId(sections[0].id);
    }
  }, [sections, selectedId]);

  // 从检查页「去这一章」跳进来：直接选中该章并闪一下，然后把参数抹掉
  const focusId = Number(params.get("section")) || null;
  useEffect(() => {
    if (!focusId || sections.length === 0) return;
    if (!sections.some((s) => s.id === focusId)) return;
    setSelectedId(focusId);
    setEditing(null);
    setHistoryFor(null);
    setFlashId(focusId);
    const timer = window.setTimeout(() => setFlashId(null), 1600);
    const next = new URLSearchParams(params);
    next.delete("section");
    setParams(next, { replace: true });
    return () => window.clearTimeout(timer);
  }, [focusId, sections, params, setParams]);

  const target = sections.reduce((sum, s) => sum + s.target_words, 0);
  const actual = sections.reduce((sum, s) => sum + s.word_count, 0);
  const selected = sections.find((s) => s.id === selectedId) ?? null;
  const strategyRows = Object.entries(
    sections.reduce<Record<string, number>>((acc, s) => {
      acc[s.strategy] = (acc[s.strategy] || 0) + 1;
      return acc;
    }, {}),
  );

  function selectSection(nextId: number) {
    if (nextId === selectedId) return;
    if (editing !== null) {
      const current = sections.find((s) => s.id === editing);
      const dirty =
        current &&
        (draftTitle !== current.title ||
          JSON.stringify(draft) !== JSON.stringify(current.blocks ?? []));
      if (dirty && !window.confirm("当前章节有未保存的修改，切换会丢弃，继续？")) return;
      setEditing(null);
    }
    setSelectedId(nextId);
    setHistoryFor(null);
    setPreview(null);
    setRevisions([]);
  }

  async function rerun() {
    if (!id) return;
    if (!confirm("重新跑一遍全流程会覆盖现有台账、正文和检查结果，继续？")) return;
    setBusy(true);
    setError(null);
    try {
      const next = await api.rerun(id);
      setJobId(next.id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function regenerate(section: Section) {
    if (!id) return;
    setBusySection(section.id);
    setError(null);
    setNote(null);
    try {
      const next = await api.regenerate(id, section.id);
      setJobId(next.id);
      setNote(`第 ${section.seq} 章已加入重写队列，完成后会自动刷新。`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusySection(null);
    }
  }

  function startEdit(section: Section) {
    setError(null);
    setNote(null);
    setEditing(section.id);
    setDraft(structuredClone(section.blocks ?? []));
    setDraftTitle(section.title);
  }

  function moveBlock(index: number, delta: number) {
    setDraft((list) => {
      const next = index + delta;
      if (next < 0 || next >= list.length) return list;
      const copy = [...list];
      [copy[index], copy[next]] = [copy[next], copy[index]];
      return copy;
    });
  }

  function removeBlock(index: number) {
    setDraft((list) => list.filter((_, i) => i !== index));
  }

  function addParagraph(after?: number) {
    setDraft((list) => {
      const block: Block = { type: "text", text: "" };
      if (after === undefined) return [...list, block];
      const next = [...list];
      next.splice(after + 1, 0, block);
      return next;
    });
  }

  function tableOp(index: number, op: "row+" | "row-" | "col+" | "col-") {
    setDraft((list) =>
      list.map((b, i) => {
        if (i !== index || b.type !== "table") return b;
        const rows = b.rows;
        const width = rows[0]?.length ?? 2;
        if (op === "row+") return { ...b, rows: [...rows, Array(width).fill("")] };
        if (op === "col+") return { ...b, rows: rows.map((row) => [...row, ""]) };
        if (op === "row-" && rows.length > 1) return { ...b, rows: rows.slice(0, -1) };
        if (op === "col-" && width > 1) return { ...b, rows: rows.map((row) => row.slice(0, -1)) };
        return b;
      }),
    );
  }

  function patchText(index: number, text: string) {
    setDraft((list) =>
      list.map((b, i) => (i === index && b.type === "text" ? { ...b, text } : b)),
    );
  }

  function patchCell(index: number, row: number, col: number, value: string) {
    setDraft((list) =>
      list.map((b, i) => {
        if (i !== index || b.type !== "table") return b;
        const rows = b.rows.map((cells, r) =>
          r === row ? cells.map((cell, c) => (c === col ? value : cell)) : cells,
        );
        return { ...b, rows };
      }),
    );
  }

  async function save(section: Section) {
    if (!id) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await api.updateSection(id, section.id, draft, section.version, draftTitle);
      setSections((list) => list.map((s) => (s.id === saved.id ? saved : s)));
      setNote(`第 ${saved.seq} 章已保存：${saved.word_count} 字，检查结果已重算。`);
      setEditing(null);
      void api.runs(id).then((r) => setUsage(r.summary));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function openHistory(section: Section) {
    if (!id) return;
    if (historyFor === section.id) {
      setHistoryFor(null);
      return;
    }
    setHistoryFor(section.id);
    setPreview(null);
    setRevLoading(true);
    try {
      setRevisions(await api.revisions(id, section.id));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRevLoading(false);
    }
  }

  async function restore(section: Section, revision: Revision) {
    if (!id) return;
    if (!confirm(`恢复到 v${revision.version}？当前内容会先存成一个新版本，可再撤回。`)) return;
    setError(null);
    try {
      const saved = await api.restoreRevision(id, section.id, revision.id);
      setSections((list) => list.map((s) => (s.id === saved.id ? saved : s)));
      setNote(`第 ${saved.seq} 章已恢复到 v${revision.version}：${saved.word_count} 字，检查已重算。`);
      setEditing(null);
      setPreview(null);
      setRevisions(await api.revisions(id, section.id));
      void api.runs(id).then((r) => setUsage(r.summary));
    } catch (e) {
      setError((e as Error).message);
    }
  }

  function handleRewriteApplied(saved: Section) {
    setSections((list) => list.map((s) => (s.id === saved.id ? saved : s)));
    setDraft(structuredClone(saved.blocks ?? []));
    setDraftTitle(saved.title);
    setNote(
      `第 ${saved.seq} 章已应用 AI 改写：${saved.word_count} 字，检查结果已重算；可在版本历史中查看或恢复旧版。`,
    );
    if (id) {
      void api.runs(id).then((r) => setUsage(r.summary));
      if (historyFor === saved.id) void api.revisions(id, saved.id).then(setRevisions);
    }
  }

  const unsavedDraft =
    editing !== null &&
    selected !== null &&
    editing === selected.id &&
    (draftTitle !== selected.title ||
      JSON.stringify(draft) !== JSON.stringify(selected.blocks ?? []));

  return (
    <div className="page">
      <TenderHeader tender={tender} active="outline" />

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      {job && (
        <div className="alert info job-banner">
          <div className="job-line">
            <span>
              {job.kind === "section"
                ? `正在重写第 ${job.payload?.seq ?? ""} 章`
                : "重新生成中"}
            </span>
            <span className="mono">{job.progress}%</span>
          </div>
          <div className="progress">
            <div className="bar" style={{ width: `${job.progress}%` }} />
          </div>
        </div>
      )}

      <div className="stat-row outline-stats">
        <div className="stat">
          <span>章节</span>
          <strong>{sections.length}</strong>
          <small>按否决条款与评分表定骨架</small>
        </div>
        <div className="stat">
          <span>目标字数</span>
          <strong>{target.toLocaleString()}</strong>
          <small>大纲阶段分配</small>
        </div>
        <div className="stat">
          <span>实际字数</span>
          <strong>{actual.toLocaleString()}</strong>
          <small>{target ? `${Math.round((actual / target) * 100)}% 达成` : "尚未生成"}</small>
        </div>
        <div className="stat">
          <span>模型调用</span>
          <strong>{usage?.calls ?? 0}</strong>
          <small>
            {usage
              ? `${(usage.prompt_tokens + usage.completion_tokens).toLocaleString()} tokens · ${Math.round(
                  usage.ms / 1000,
                )}s`
              : "计时与 token 用量"}
          </small>
        </div>
        <button className="primary" onClick={() => void rerun()} disabled={busy}>
          {sections.length ? "重新生成" : "生成标书"}
        </button>
      </div>

      {sections.length === 0 ? (
        <section className="panel">
          <p className="empty">还没有章节。点“生成标书”跑完整流程。</p>
        </section>
      ) : (
        <div className="outline-workspace">
          <aside className="outline-side" aria-label="章节目录">
            <div className="outline-side-head">
              <div>
                <strong>章节目录</strong>
                <small>
                  {sections.length} 章 · 目标 {target.toLocaleString()} 字 · 已成稿{" "}
                  {actual.toLocaleString()} 字
                </small>
              </div>
            </div>
            <div className="word-progress outline-side-progress">
              <div
                className="word-progress-bar"
                style={{
                  width: `${target ? Math.min(100, Math.round((actual / target) * 100)) : 0}%`,
                }}
              />
            </div>
            {strategyRows.length > 0 && (
              <div className="outline-strategy-strip">
                {strategyRows.map(([key, count]) => (
                  <span className="outline-strategy-item" key={key}>
                    <span className={`tag ${key}`}>{STRATEGY_TEXT[key] ?? key}</span>
                    <b>{count}</b>
                  </span>
                ))}
              </div>
            )}
            <ol className="outline-tree">
              {sections.map((s) => (
                <li
                  key={s.id}
                  id={`section-${s.id}`}
                  className={`${selectedId === s.id ? "open" : ""}${flashId === s.id ? " flash" : ""}`}
                >
                  <button
                    type="button"
                    className="outline-tree-row"
                    aria-current={selectedId === s.id ? "true" : undefined}
                    onClick={() => selectSection(s.id)}
                  >
                    <span className="seq">{String(s.seq).padStart(2, "0")}</span>
                    <span className="outline-tree-main">
                      <span className="outline-title">{s.title}</span>
                      <span className="outline-tree-meta">
                        <span className={`tag ${s.strategy}`}>
                          {STRATEGY_TEXT[s.strategy] ?? s.strategy}
                        </span>
                        <span>
                          {s.word_count} / {s.target_words || "—"} 字
                        </span>
                      </span>
                      <span className="word-bar">
                        <i
                          style={{
                            width: `${
                              s.target_words
                                ? Math.min(100, Math.round((s.word_count / s.target_words) * 100))
                                : 0
                            }%`,
                          }}
                        />
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ol>
          </aside>

          <section
            className={`panel outline-detail${selected && flashId === selected.id ? " flash" : ""}`}
            aria-label="当前章节"
          >
            {!selected ? (
              <p className="empty">从左侧选择一章开始查看。</p>
            ) : (
              <>
                <header className="outline-detail-head">
                  <div className="outline-detail-title">
                    <span className="eyebrow">
                      第 {selected.seq} 章 · {STRATEGY_TEXT[selected.strategy] ?? selected.strategy}
                    </span>
                    <h2>{selected.title}</h2>
                    <div className="outline-detail-meta">
                      <span>
                        {selected.word_count} / {selected.target_words || "—"} 字
                      </span>
                      <span>v{selected.version}</span>
                      {selected.citations && selected.citations.length > 0 && (
                        <span>引用素材 {selected.citations.length}</span>
                      )}
                    </div>
                  </div>
                  <div className="outline-tools">
                    {editing === selected.id ? (
                      <>
                        <button
                          className="primary"
                          disabled={saving}
                          onClick={() => void save(selected)}
                        >
                          {saving ? "保存中…" : "保存并重算检查"}
                        </button>
                        <button
                          className="ghost"
                          disabled={saving}
                          onClick={() => setEditing(null)}
                        >
                          取消
                        </button>
                      </>
                    ) : (
                      <>
                        <button className="ghost" onClick={() => startEdit(selected)}>
                          编辑内容
                        </button>
                        <button
                          className="ghost"
                          disabled={busySection === selected.id}
                          onClick={() => void regenerate(selected)}
                        >
                          {busySection === selected.id ? "重写中…" : "重跑本章"}
                        </button>
                        <button className="ghost" onClick={() => void openHistory(selected)}>
                          {historyFor === selected.id ? "收起历史" : "历史"}
                        </button>
                      </>
                    )}
                  </div>
                </header>

                {historyFor === selected.id && (
                  <div className="revision-panel">
                    <div className="revision-head">
                      <strong>版本历史</strong>
                      <small>{revLoading ? "加载中…" : `最近 ${revisions.length} 版`}</small>
                    </div>
                    {!revLoading && revisions.length === 0 && (
                      <p className="muted">还没有历史版本。</p>
                    )}
                    <ul className="revision-list">
                      {revisions.map((rev) => (
                        <li key={rev.id}>
                          <div className="revision-row">
                            <span className="mono">v{rev.version}</span>
                            <span>{REVISION_SOURCE[rev.source] ?? rev.source}</span>
                            <span className="muted">
                              {rev.word_count} 字 · {fmtTime(rev.created_at)}
                            </span>
                            <button
                              className="ghost"
                              onClick={() => setPreview(preview === rev.id ? null : rev.id)}
                            >
                              {preview === rev.id ? "收起" : "预览"}
                            </button>
                            <button className="ghost" onClick={() => void restore(selected, rev)}>
                              恢复
                            </button>
                          </div>
                          {preview === rev.id && (
                            <pre className="revision-preview">{previewText(rev.blocks)}</pre>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {editing === selected.id ? (
                  <div className="editor">
                    <label className="edit-block">
                      <span className="edit-label">章节标题</span>
                      <input
                        className="title-input"
                        value={draftTitle}
                        maxLength={200}
                        onChange={(e) => setDraftTitle(e.target.value)}
                      />
                    </label>
                    {draft.length === 0 && (
                      <p className="muted">这一章没有内容，可以从“重跑本章”开始。</p>
                    )}
                    {draft.map((block, index) => (
                      <div className="edit-block" key={`${block.type}-${index}`}>
                        <div className="edit-tools">
                          <span className="edit-label">
                            {block.type === "text" ? `段落 ${index + 1}` : `表格 ${index + 1}`}
                          </span>
                          <button
                            className="ghost mini"
                            disabled={index === 0}
                            onClick={() => moveBlock(index, -1)}
                          >
                            上移
                          </button>
                          <button
                            className="ghost mini"
                            disabled={index === draft.length - 1}
                            onClick={() => moveBlock(index, 1)}
                          >
                            下移
                          </button>
                          {block.type === "text" ? (
                            <>
                              <button
                                className="ghost mini ai"
                                disabled={unsavedDraft}
                                title={
                                  unsavedDraft ? "当前有未保存的修改，请先保存" : "AI 改写此段"
                                }
                                onClick={() =>
                                  setRewriteTarget({ section: selected, blockIndex: index })
                                }
                              >
                                ✨ AI 改写
                              </button>
                              <button className="ghost mini" onClick={() => addParagraph(index)}>
                                下方加段落
                              </button>
                            </>
                          ) : (
                            <>
                              <button className="ghost mini" onClick={() => tableOp(index, "row+")}>
                                加行
                              </button>
                              <button className="ghost mini" onClick={() => tableOp(index, "row-")}>
                                删行
                              </button>
                              <button className="ghost mini" onClick={() => tableOp(index, "col+")}>
                                加列
                              </button>
                              <button className="ghost mini" onClick={() => tableOp(index, "col-")}>
                                删列
                              </button>
                            </>
                          )}
                          <button
                            className="ghost mini danger"
                            onClick={() => removeBlock(index)}
                          >
                            删除
                          </button>
                        </div>
                        {block.type === "text" ? (
                          <>
                            <textarea
                              value={block.text}
                              rows={Math.min(12, Math.max(3, Math.ceil(block.text.length / 42)))}
                              onChange={(e) => patchText(index, e.target.value)}
                            />
                            {fillImageFiles(block.text).length > 0 && (
                              <div className="edit-fill-images">
                                <span className="edit-label">已插入签章图片（导出时嵌入文档）</span>
                                <div className="edit-fill-image-row">
                                  {fillImageFiles(block.text).map((file, n) => (
                                    <img
                                      key={`${file}-${n}`}
                                      src={fillImageUrl(id ?? "", file)}
                                      alt="签章图片"
                                      title="签章图片"
                                    />
                                  ))}
                                </div>
                              </div>
                            )}
                          </>
                        ) : (
                          <div className="edit-table-wrap">
                            <table className="edit-table">
                              <tbody>
                                {block.rows.map((row, r) => (
                                  <tr key={r}>
                                    {row.map((cell, c) => (
                                      <td key={c}>
                                        <input
                                          value={cell}
                                          onChange={(e) => patchCell(index, r, c, e.target.value)}
                                        />
                                      </td>
                                    ))}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                            {block.rows.some((row) => row.some((cell) => fillImageFiles(cell).length > 0)) && (
                              <div className="edit-fill-images">
                                <span className="edit-label">表格内已插入签章图片（导出时嵌入文档）</span>
                                <div className="edit-fill-image-row">
                                  {block.rows.flatMap((row, r) =>
                                    row.flatMap((cell, c) =>
                                      fillImageFiles(cell).map((file, n) => (
                                        <img
                                          key={`${r}-${c}-${file}-${n}`}
                                          src={fillImageUrl(id ?? "", file)}
                                          alt="签章图片"
                                          title="签章图片"
                                        />
                                      )),
                                    ),
                                  )}
                                </div>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    ))}
                    <button className="ghost" onClick={() => addParagraph()}>
                      ＋ 在末尾加段落
                    </button>
                  </div>
                ) : selected.body ? (
                  <div className="outline-detail-body">
                    <p>{selected.body}</p>
                    {selected.citations && selected.citations.length > 0 && (
                      <div className="section-citations">
                        <span className="edit-label">生成引用素材</span>
                        <div className="rewrite-citation-list">
                          {selected.citations.map((c, idx) => (
                            <span className="know-tag" key={`${c.chunk_id ?? idx}-${idx}`}>
                              《{c.title ?? c.filename ?? "企业素材"}》
                              {c.heading ? ` · ${c.heading}` : ""}
                              {c.page ? ` · 第 ${c.page} 页` : ""}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <p className="muted">这一章没有正文（可能是空壳总标题）。</p>
                )}
              </>
            )}
          </section>
        </div>
      )}

      {rewriteTarget && id && (
        <RewriteModal
          tenderId={id}
          section={rewriteTarget.section}
          blockIndex={rewriteTarget.blockIndex}
          onClose={() => setRewriteTarget(null)}
          onApplied={handleRewriteApplied}
        />
      )}
    </div>
  );
}