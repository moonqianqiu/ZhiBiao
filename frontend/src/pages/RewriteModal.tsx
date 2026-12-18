import { useEffect, useState } from "react";
import { api, type RewriteSuggestion, type Section } from "../api";
import { IconSpark } from "../components/Icons";
import { useJob } from "../useJob";

type Mode = "expand" | "polish" | "shorten" | "rewrite";

const MODES: Array<{ key: Mode; label: string; desc: string }> = [
  { key: "expand", label: "扩写", desc: "补充实施步骤、控制要点与响应说明，保持事实不变" },
  { key: "polish", label: "润色", desc: "修正语病与重复，表达更专业清晰，篇幅基本不变" },
  { key: "shorten", label: "缩写", desc: "保留关键事实，压缩空话与重复" },
  { key: "rewrite", label: "重写", desc: "换一种结构重新组织，响应点与事实不变" },
];

const MODE_LABEL: Record<string, string> = {
  expand: "扩写",
  polish: "润色",
  shorten: "缩写",
  rewrite: "重写",
};

function defaultTarget(mode: Mode, length: number): number {
  if (mode === "expand") return Math.min(4000, Math.max(200, Math.round(length * 2)));
  if (mode === "shorten") return Math.max(40, Math.round(length * 0.6));
  return length;
}

interface Props {
  tenderId: string;
  section: Section;
  blockIndex: number;
  onClose: () => void;
  onApplied: (saved: Section) => void;
}

export default function RewriteModal({ tenderId, section, blockIndex, onClose, onApplied }: Props) {
  const block = section.blocks?.[blockIndex];
  const original = block && block.type === "text" ? block.text : "";
  const [mode, setMode] = useState<Mode>("expand");
  const [targetWords, setTargetWords] = useState<number>(() =>
    defaultTarget("expand", original.trim().length),
  );
  const [instruction, setInstruction] = useState("");
  const [useMaterials, setUseMaterials] = useState(true);
  const [phase, setPhase] = useState<"setup" | "running" | "preview">("setup");
  const [jobId, setJobId] = useState<string | null>(null);
  const [suggestion, setSuggestion] = useState<RewriteSuggestion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);

  const job = useJob(jobId, (done) => {
    if (done.status === "done") {
      const rid = String(done.payload?.rewrite_id || "");
      if (!rid) {
        setError("改写任务已完成，但没有返回建议内容");
        setPhase("setup");
        setJobId(null);
        return;
      }
      api
        .rewriteSuggestion(tenderId, rid)
        .then((res) => {
          setSuggestion(res);
          setPhase("preview");
          setJobId(null);
        })
        .catch((e) => {
          setError((e as Error).message);
          setPhase("setup");
          setJobId(null);
        });
    } else if (done.status === "failed") {
      setError(done.error || "改写失败，请稍后重试");
      setPhase("setup");
      setJobId(null);
    } else {
      setError("改写任务已取消");
      setPhase("setup");
      setJobId(null);
    }
  });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && phase !== "running" && !applying) void abandon();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  function changeMode(next: Mode) {
    setMode(next);
    setTargetWords(defaultTarget(next, original.trim().length));
  }

  async function start() {
    if (!original.trim() || phase === "running") return;
    setError(null);
    setPhase("running");
    try {
      const next = await api.rewriteSection(tenderId, section.id, {
        block_index: blockIndex,
        mode,
        target_words: mode === "expand" || mode === "shorten" ? targetWords : null,
        instruction: instruction.trim(),
        use_materials: useMaterials,
      });
      setJobId(next.id);
    } catch (e) {
      setError((e as Error).message);
      setPhase("setup");
    }
  }

  async function abandon() {
    if (suggestion && suggestion.status === "pending") {
      try {
        await api.discardRewrite(tenderId, suggestion.id);
      } catch {
        /* 放弃失败不阻塞关闭 */
      }
    }
    onClose();
  }

  async function apply() {
    if (!suggestion || applying) return;
    setApplying(true);
    setError(null);
    try {
      const saved = await api.applyRewrite(tenderId, suggestion.id);
      onApplied(saved);
      onClose();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setApplying(false);
    }
  }

  function regenerate() {
    setSuggestion(null);
    setPhase("setup");
    setError(null);
  }

  const before = suggestion?.original_text ?? original;
  const after = suggestion?.proposed_text ?? "";
  const meta = suggestion?.meta ?? {};
  const target = typeof meta.target_words === "number" ? meta.target_words : targetWords;
  const beforeLen = before.trim().length;
  const afterLen = after.trim().length;
  const delta = afterLen - beforeLen;
  const paragraphs = after.split(/\n+/).filter((p) => p.trim());

  return (
    <div
      className="rewrite-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="AI 段落改写"
      onMouseDown={(e) => {
        if (e.target === e.currentTarget && phase !== "running" && !applying) void abandon();
      }}
    >
      <div className="rewrite-modal">
        <header className="rewrite-head">
          <div>
            <span className="eyebrow">段落级 AI 改写 · {section.title}</span>
            <h2>
              <IconSpark width={18} height={18} /> 第 {blockIndex + 1} 段
            </h2>
          </div>
          <button
            className="ghost small"
            disabled={phase === "running" || applying}
            onClick={() => void abandon()}
          >
            关闭
          </button>
        </header>

        {error && <div className="alert bad">{error}</div>}

        {phase === "setup" && (
          <>
            <div className="rewrite-section">
              <span className="edit-label">原文（{beforeLen} 字）</span>
              <pre className="rewrite-original">{original}</pre>
            </div>

            <div className="rewrite-section">
              <span className="edit-label">改写模式</span>
              <div className="rewrite-modes">
                {MODES.map((m) => (
                  <button
                    key={m.key}
                    className={`rewrite-mode${mode === m.key ? " active" : ""}`}
                    onClick={() => changeMode(m.key)}
                  >
                    <strong>{m.label}</strong>
                    <small>{m.desc}</small>
                  </button>
                ))}
              </div>
            </div>

            <div className="rewrite-options">
              {(mode === "expand" || mode === "shorten") && (
                <label className="profile-field">
                  <span>目标字数</span>
                  <input
                    type="number"
                    min={40}
                    max={4000}
                    value={targetWords}
                    onChange={(e) => setTargetWords(Number(e.target.value) || 40)}
                  />
                  <small>范围 40–4000 字，默认按原文长度估算</small>
                </label>
              )}
              <label className="profile-field span-2">
                <span>补充要求（可选）</span>
                <input
                  value={instruction}
                  maxLength={500}
                  placeholder="如：突出实施步骤与质量保障，语气正式一些"
                  onChange={(e) => setInstruction(e.target.value)}
                />
                <small>会作为偏好传给模型，不得编造未提供的事实</small>
              </label>
              <label className="rewrite-check">
                <input
                  type="checkbox"
                  checked={useMaterials}
                  onChange={(e) => setUseMaterials(e.target.checked)}
                />
                <span>
                  <strong>引用企业素材库</strong>
                  <small>按本章标题、评分要求与原文检索启用文档，引用来源会列在预览中</small>
                </span>
              </label>
            </div>

            <footer className="rewrite-foot">
              <small className="muted">
                生成结果先展示对比，不会直接改正文；应用后进入版本历史并重算检查。
              </small>
              <div>
                <button className="ghost" onClick={() => void abandon()}>
                  取消
                </button>
                <button className="primary" disabled={!original.trim()} onClick={() => void start()}>
                  生成改写建议
                </button>
              </div>
            </footer>
          </>
        )}

        {phase === "running" && (
          <div className="rewrite-running">
            <IconSpark width={28} height={28} />
            <strong>正在生成改写建议…</strong>
            <p className="muted">检索企业素材并调用模型改写，通常需要十几秒，完成后会展示原文与新文对比。</p>
            <div className="progress">
              <div className="bar" style={{ width: `${job?.progress ?? 5}%` }} />
            </div>
            <span className="mono">{job?.progress ?? 0}%</span>
          </div>
        )}

        {phase === "preview" && suggestion && (
          <>
            <div className="rewrite-summary">
              <span className="status-chip ok">{MODE_LABEL[suggestion.mode] ?? suggestion.mode}完成</span>
              <span className="muted small">
                {beforeLen} 字 → {afterLen} 字（目标约 {target} 字）
              </span>
              <span className={`rewrite-delta${delta >= 0 ? " up" : " down"}`}>
                {delta >= 0 ? "+" : ""}
                {delta} 字
              </span>
              {typeof meta.elapsed_ms === "number" && (
                <span className="muted small">耗时 {(meta.elapsed_ms / 1000).toFixed(1)}s</span>
              )}
            </div>

            {suggestion.citations.length > 0 && (
              <div className="rewrite-citations">
                <span className="edit-label">引用素材</span>
                <div className="rewrite-citation-list">
                  {suggestion.citations.map((c, idx) => (
                    <span className="know-tag" key={`${c.chunk_id}-${idx}`}>
                      《{c.title}》{c.heading ? ` · ${c.heading}` : ""}
                      {c.page ? ` · 第 ${c.page} 页` : ""}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div className="rewrite-diff">
              <div className="rewrite-diff-col">
                <div className="rewrite-diff-head">
                  <span className="edit-label">原文</span>
                  <span className="muted small">{beforeLen} 字</span>
                </div>
                <div className="rewrite-diff-body old">
                  <p>{before}</p>
                </div>
              </div>
              <div className="rewrite-diff-col">
                <div className="rewrite-diff-head">
                  <span className="edit-label">改写建议（{paragraphs.length} 段）</span>
                  <span className="muted small">{afterLen} 字</span>
                </div>
                <div className="rewrite-diff-body new">
                  {paragraphs.map((p, i) => (
                    <p key={i}>{p}</p>
                  ))}
                </div>
              </div>
            </div>

            <footer className="rewrite-foot">
              <small className="muted">
                应用后会替换保存版本中的第 {suggestion.block_index + 1} 段，并自动保存旧版快照。
              </small>
              <div>
                <button className="ghost" disabled={applying} onClick={() => void abandon()}>
                  放弃
                </button>
                <button className="ghost" disabled={applying} onClick={regenerate}>
                  重新生成
                </button>
                <button className="primary" disabled={applying} onClick={() => void apply()}>
                  {applying ? "应用中…" : "应用修改"}
                </button>
              </div>
            </footer>
          </>
        )}
      </div>
    </div>
  );
}