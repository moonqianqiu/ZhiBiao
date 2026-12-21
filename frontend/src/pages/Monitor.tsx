import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import type { AuditLog, AuditResult, UsageDashboard } from "../api";
import { api } from "../api";
import { fmtTime } from "../format";

const ACTION_LABELS: Record<string, string> = {
  "tender.upload": "上传招标文件",
  "tender.rerun": "整体重跑",
  "tender.extract_rerun": "重跑抽取模块",
  "tender.delete": "移入回收站",
  "tender.restore": "恢复项目",
  "tender.purge": "彻底删除项目",
  "section.update": "保存章节修改",
  "section.restore_revision": "恢复章节版本",
  "section.regenerate": "重跑章节",
  "placeholder.fill": "填入单个占位符",
  "autofill.apply": "批量回填",
  "quote.save": "保存报价",
  "tech_params.save": "保存技术参数",
  "tech_params.auto": "自动生成技术参数",
  "tech_params.products.save": "保存拟投产品并匹配",
  "export.request": "提交导出任务",
  "export.sync": "同步导出",
  "export.delete": "删除导出成品",
  "export.prune": "清理导出历史",
  "template.upload": "上传公司模板",
  "template.delete": "移除公司模板",
  "checkreport.export": "导出自查表",
  "bidder.profile.save": "保存投标人资料",
  "bidder.materials.save": "保存业绩与人员",
  "bidcheck.upload": "上传标书体检",
  "bidcheck.delete": "删除体检记录",
  "job.cancel": "取消任务",
  "job.done": "任务完成",
  "job.failed": "任务失败",
  "job.cancelled": "任务已中止",
  "auth.bootstrap": "初始化管理员",
  "auth.login": "登录",
  "auth.logout": "退出登录",
  "auth.password_change": "修改密码",
  "user.create": "创建用户",
  "user.update": "修改用户",
  "user.delete": "删除用户",
  "user.reset_password": "重置用户密码",
  "audit.clear": "清空审计日志",
  "usage.clear": "清空用量记录",
};

const DETAIL_LABELS: Record<string, string> = {
  filename: "文件",
  size: "大小",
  bytes: "字节",
  job_id: "任务",
  kind: "类型",
  module: "模块",
  seq: "章节",
  title: "标题",
  version: "版本",
  word_count: "字数",
  applied: "回填",
  sections: "章节",
  toc: "目录",
  verify: "核对",
  keep: "保留",
  removed: "清理",
  elapsed_ms: "耗时",
  error: "错误",
  status: "状态",
  username: "账号",
  role: "角色",
  changed: "变更项",
  via: "来源",
  reason: "原因",
};

function actionLabel(action: string): string {
  return ACTION_LABELS[action] || action;
}

function fmtNum(n: number): string {
  return new Intl.NumberFormat("zh-CN").format(n || 0);
}

function fmtMs(ms: number): string {
  if (!ms) return "0 ms";
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60000) return `${(ms / 1000).toFixed(1)} s`;
  return `${(ms / 60000).toFixed(1)} min`;
}

function detailText(item: AuditLog): string {
  const entries = Object.entries(item.detail || {}).filter(
    ([, v]) => v !== null && v !== undefined && v !== "",
  );
  if (entries.length === 0) return "-";
  return entries
    .slice(0, 4)
    .map(([k, v]) => {
      const label = DETAIL_LABELS[k] || k;
      const raw = typeof v === "string" ? v : JSON.stringify(v);
      return `${label}: ${raw.length > 42 ? `${raw.slice(0, 42)}…` : raw}`;
    })
    .join(" · ");
}

function TrendChart({ data }: { data: UsageDashboard["daily"] }) {
  const max = Math.max(...data.map((d) => d.tokens), 1);
  const interval = Math.max(1, Math.ceil(data.length / 8));
  const total = data.reduce((sum, d) => sum + d.tokens, 0);
  if (!data.length) return <div className="monitor-empty">暂无用量数据</div>;
  return (
    <div className="monitor-trend">
      <div className="monitor-trend-head">
        <div>
          <strong>每日 Token 消耗</strong>
          <small>输入 + 输出 token</small>
        </div>
        <span className="monitor-trend-total">合计 {fmtNum(total)} tokens</span>
      </div>
      <div className="monitor-bars" role="img" aria-label="每日 Token 消耗柱状图">
        {data.map((d, i) => {
          const height = d.tokens > 0 ? Math.max(3, Math.round((d.tokens / max) * 100)) : 0;
          return (
            <div
              className="monitor-bar-slot"
              key={d.date}
              title={`${d.date}｜${fmtNum(d.tokens)} tokens｜${d.calls} 次调用｜${fmtMs(d.ms)}`}
            >
              <div className="monitor-bar-fill" style={{ height: `${height}%` }} />
              {(i % interval === 0 || i === data.length - 1) && (
                <span className="monitor-bar-label">{d.date.slice(5)}</span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function DistList({
  title,
  hint,
  items,
}: {
  title: string;
  hint: string;
  items: Array<{ name: string; calls: number; tokens: number; ms: number; errors: number }>;
}) {
  const max = Math.max(...items.map((x) => x.tokens), 1);
  return (
    <div className="monitor-dist-card">
      <div className="monitor-dist-head">
        <strong>{title}</strong>
        <small>{hint}</small>
      </div>
      {items.length === 0 ? (
        <div className="monitor-empty">暂无数据</div>
      ) : (
        <div className="monitor-dist-list">
          {items.slice(0, 6).map((item) => (
            <div className="monitor-dist-row" key={item.name}>
              <div className="monitor-dist-label">
                <span title={item.name}>{item.name}</span>
                <small>
                  {fmtNum(item.tokens)} tok · {item.calls} 次
                </small>
              </div>
              <div className="monitor-dist-track">
                <div
                  className="monitor-dist-fill"
                  style={{ width: `${Math.max(2, Math.round((item.tokens / max) * 100))}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function Monitor() {
  const [days, setDays] = useState(30);
  const [usage, setUsage] = useState<UsageDashboard | null>(null);
  const [usageLoading, setUsageLoading] = useState(true);
  const [audit, setAudit] = useState<AuditResult | null>(null);
  const [auditLoading, setAuditLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [action, setAction] = useState("");
  const [result, setResult] = useState("");
  const [page, setPage] = useState(0);
  const [tick, setTick] = useState(0);
  const [clearingUsage, setClearingUsage] = useState(false);
  const [clearingAudit, setClearingAudit] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const pageSize = 20;

  async function clearUsage() {
    if (
      !window.confirm(
        "确定清空全部用量记录？包含模型调用次数、token 与耗时统计，清理后不可恢复。",
      )
    ) {
      return;
    }
    setError(null);
    setNotice(null);
    setClearingUsage(true);
    try {
      const { deleted } = await api.clearUsage();
      setNotice(`已清空 ${deleted} 条用量记录。`);
      setTick((x) => x + 1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setClearingUsage(false);
    }
  }

  async function clearAudit() {
    const scoped = Boolean(action || result);
    const count = audit?.total ?? 0;
    const target = scoped ? "当前筛选下的" : "全部";
    if (
      !window.confirm(
        `确定清空${target} ${count} 条审计日志？清理后不可恢复，本次清理动作会留一条审计记录。`,
      )
    ) {
      return;
    }
    setError(null);
    setNotice(null);
    setClearingAudit(true);
    try {
      const { deleted } = await api.clearAudit({
        action: action || undefined,
        result: result || undefined,
      });
      setNotice(`已清理 ${deleted} 条审计日志，清理动作已记入审计。`);
      setPage(0);
      setTick((x) => x + 1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setClearingAudit(false);
    }
  }

  useEffect(() => {
    let alive = true;
    setUsageLoading(true);
    setError(null);
    api
      .usage(days)
      .then((data) => alive && setUsage(data))
      .catch((e) => alive && setError((e as Error).message))
      .finally(() => alive && setUsageLoading(false));
    return () => {
      alive = false;
    };
  }, [days, tick]);

  useEffect(() => {
    let alive = true;
    setAuditLoading(true);
    setError(null);
    api
      .audit({ action: action || undefined, result: result || undefined, limit: pageSize, offset: page * pageSize })
      .then((data) => alive && setAudit(data))
      .catch((e) => alive && setError((e as Error).message))
      .finally(() => alive && setAuditLoading(false));
    return () => {
      alive = false;
    };
  }, [action, result, page, tick]);

  const avgMs = useMemo(() => {
    if (!usage || !usage.totals.calls) return 0;
    return Math.round(usage.totals.ms / usage.totals.calls);
  }, [usage]);

  const errorRate = useMemo(() => {
    if (!usage || !usage.totals.calls) return "0%";
    return `${((usage.totals.errors / usage.totals.calls) * 100).toFixed(1)}%`;
  }, [usage]);

  const totalPages = audit ? Math.max(1, Math.ceil(audit.total / pageSize)) : 1;

  return (
    <div className="page monitor-page">
      <header className="page-head monitor-head">
        <div>
          <p className="eyebrow">运行观测 · 可追溯</p>
          <h1>用量与审计</h1>
        </div>
        <div className="monitor-head-actions">
          <div className="monitor-range" role="group" aria-label="统计时间范围">
            {[7, 30, 90].map((n) => (
              <button
                key={n}
                type="button"
                className={days === n ? "active" : ""}
                onClick={() => setDays(n)}
              >
                近 {n} 天
              </button>
            ))}
          </div>
          <button type="button" className="ghost" onClick={() => setTick((x) => x + 1)}>
            刷新
          </button>
        </div>
      </header>

      {error && <div className="alert bad">{error}</div>}
      {notice && <div className="alert info">{notice}</div>}

      <section className="monitor-section">
        <div className="monitor-section-title">
          <h2>用量看板</h2>
          <div className="monitor-title-side">
            <small>{usageLoading ? "加载中…" : `最近 ${usage?.days ?? days} 天 · 模型调用与 token 消耗`}</small>
            <button
              type="button"
              className="ghost small danger"
              disabled={clearingUsage || usageLoading || !usage || (usage.totals.calls === 0 && usage.by_tender.length === 0)}
              onClick={() => void clearUsage()}
            >
              {clearingUsage ? "清理中…" : "清空用量"}
            </button>
          </div>
        </div>

        <div className="monitor-cards">
          <div className="monitor-card">
            <span className="monitor-card-label">模型调用次数</span>
            <strong>{usage ? fmtNum(usage.totals.calls) : "—"}</strong>
            <small>含抽取、写作、改写等全部调用</small>
          </div>
          <div className="monitor-card accent">
            <span className="monitor-card-label">Token 总量</span>
            <strong>{usage ? fmtNum(usage.totals.tokens) : "—"}</strong>
            <small>
              输入 {usage ? fmtNum(usage.totals.prompt_tokens) : "—"} · 输出{" "}
              {usage ? fmtNum(usage.totals.completion_tokens) : "—"}
            </small>
          </div>
          <div className="monitor-card">
            <span className="monitor-card-label">平均耗时</span>
            <strong>{usage ? fmtMs(avgMs) : "—"}</strong>
            <small>累计 {usage ? fmtMs(usage.totals.ms) : "—"}</small>
          </div>
          <div className={`monitor-card ${usage && usage.totals.errors > 0 ? "warn" : ""}`}>
            <span className="monitor-card-label">异常调用</span>
            <strong>{usage ? fmtNum(usage.totals.errors) : "—"}</strong>
            <small>异常率 {errorRate}</small>
          </div>
          <div className="monitor-card">
            <span className="monitor-card-label">活跃项目</span>
            <strong>{usage ? fmtNum(usage.by_tender.length) : "—"}</strong>
            <small>有模型调用记录的项目</small>
          </div>
        </div>

        {usage && <TrendChart data={usage.daily} />}

        <div className="monitor-dist-grid">
          <DistList
            title="按模型分布"
            hint="哪个模型消耗最多"
            items={(usage?.by_model ?? []).map((x) => ({ name: x.model || "未记录", ...x }))}
          />
          <DistList
            title="按阶段分布"
            hint="抽取 / 写作各占多少"
            items={(usage?.by_stage ?? []).map((x) => ({ name: x.stage || "未记录", ...x }))}
          />
        </div>

        <div className="panel monitor-project-panel">
          <div className="panel-head">
            <h2>按项目用量</h2>
            <small className="muted">按 token 消耗排序，最多显示 20 个项目</small>
          </div>
          {!usage || usage.by_tender.length === 0 ? (
            <div className="monitor-empty">还没有项目用量记录，上传招标文件并运行流程后就会出现。</div>
          ) : (
            <div className="monitor-table-wrap">
              <table className="monitor-table">
                <thead>
                  <tr>
                    <th>项目</th>
                    <th>调用次数</th>
                    <th>Token</th>
                    <th>输入 / 输出</th>
                    <th>累计耗时</th>
                    <th>异常</th>
                  </tr>
                </thead>
                <tbody>
                  {usage.by_tender.map((row) => (
                    <tr key={row.tender_id}>
                      <td>
                        <Link className="monitor-project-link" to={`/tenders/${row.tender_id}/outline`}>
                          {row.filename}
                        </Link>
                      </td>
                      <td>{fmtNum(row.calls)}</td>
                      <td>{fmtNum(row.tokens)}</td>
                      <td className="muted-cell">
                        {fmtNum(row.prompt_tokens)} / {fmtNum(row.completion_tokens)}
                      </td>
                      <td>{fmtMs(row.ms)}</td>
                      <td>{row.errors > 0 ? <span className="monitor-badge bad">{row.errors}</span> : "0"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="panel monitor-project-panel">
          <div className="panel-head">
            <h2>按用户用量</h2>
            <small className="muted">按项目归属统计</small>
          </div>
          {!usage || usage.by_user.length === 0 ? (
            <div className="monitor-empty">还没有用户用量记录。</div>
          ) : (
            <div className="monitor-table-wrap">
              <table className="monitor-table">
                <thead>
                  <tr>
                    <th>用户</th>
                    <th>账号</th>
                    <th>调用次数</th>
                    <th>Token</th>
                    <th>输入 / 输出</th>
                    <th>累计耗时</th>
                    <th>异常</th>
                  </tr>
                </thead>
                <tbody>
                  {usage.by_user.map((row) => (
                    <tr key={row.user_id || "unowned"}>
                      <td>
                        <strong>{row.display_name}</strong>
                      </td>
                      <td className="muted-cell">{row.username || "-"}</td>
                      <td>{fmtNum(row.calls)}</td>
                      <td>{fmtNum(row.tokens)}</td>
                      <td className="muted-cell">
                        {fmtNum(row.prompt_tokens)} / {fmtNum(row.completion_tokens)}
                      </td>
                      <td>{fmtMs(row.ms)}</td>
                      <td>{row.errors > 0 ? <span className="monitor-badge bad">{row.errors}</span> : "0"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      <section className="monitor-section">
        <div className="monitor-section-title">
          <h2>审计日志</h2>
          <div className="monitor-title-side">
            <small>记录关键操作，按时间倒序展示</small>
            <button
              type="button"
              className="ghost small danger"
              disabled={clearingAudit || auditLoading || !audit || audit.total === 0}
              onClick={() => void clearAudit()}
            >
              {clearingAudit ? "清理中…" : action || result ? "清理当前筛选" : "清空审计日志"}
            </button>
          </div>
        </div>
        <div className="panel monitor-audit-panel">
          <div className="monitor-filters">
            <label>
              <span>动作</span>
              <select
                value={action}
                onChange={(e) => {
                  setAction(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">全部动作</option>
                {(audit?.actions ?? []).map((item) => (
                  <option key={item} value={item}>
                    {actionLabel(item)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>结果</span>
              <select
                value={result}
                onChange={(e) => {
                  setResult(e.target.value);
                  setPage(0);
                }}
              >
                <option value="">全部结果</option>
                <option value="ok">成功</option>
                <option value="error">失败</option>
              </select>
            </label>
            <span className="monitor-total">
              共 {auditLoading ? "…" : audit?.total ?? 0} 条记录
            </span>
          </div>

          {!audit || audit.items.length === 0 ? (
            <div className="monitor-empty">{auditLoading ? "正在加载审计日志…" : "暂无符合条件的审计记录"}</div>
          ) : (
            <div className="monitor-table-wrap">
              <table className="monitor-table audit-table">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>操作人</th>
                    <th>操作</th>
                    <th>项目</th>
                    <th>对象</th>
                    <th>结果</th>
                    <th>详情</th>
                  </tr>
                </thead>
                <tbody>
                  {audit.items.map((item: AuditLog) => (
                    <tr key={item.id}>
                      <td className="nowrap">{fmtTime(item.created_at)}</td>
                      <td>
                        <span className="audit-actor">{item.actor_name || "local"}</span>
                      </td>
                      <td>
                        <span className="audit-action">{actionLabel(item.action)}</span>
                        <small className="audit-action-code">{item.action}</small>
                      </td>
                      <td>
                        {item.tender_filename ? (
                          item.tender_id && !item.tender_filename.startsWith("已删除") ? (
                            <Link className="monitor-project-link" to={`/tenders/${item.tender_id}/check`}>
                              {item.tender_filename}
                            </Link>
                          ) : (
                            <span>{item.tender_filename}</span>
                          )
                        ) : (
                          <span className="muted-cell">-</span>
                        )}
                      </td>
                      <td className="muted-cell">
                        {item.object_type || "-"}
                        {item.object_id ? ` #${item.object_id.slice(0, 12)}` : ""}
                      </td>
                      <td>
                        <span className={`monitor-badge ${item.result === "error" ? "bad" : "ok"}`}>
                          {item.result === "error" ? "失败" : "成功"}
                        </span>
                      </td>
                      <td className="audit-detail" title={JSON.stringify(item.detail, null, 2)}>
                        {detailText(item)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {audit && audit.total > pageSize && (
            <div className="monitor-pager">
              <button
                type="button"
                className="ghost"
                disabled={page <= 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
              >
                上一页
              </button>
              <span>
                第 {page + 1} / {totalPages} 页
              </span>
              <button
                type="button"
                className="ghost"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
              >
                下一页
              </button>
            </div>
          )}
        </div>
      </section>
    </div>
  );
}