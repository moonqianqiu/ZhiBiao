import { useEffect, useState } from "react";
import {
  api,
  type Materials,
  type PerformanceItem,
  type PersonItem,
} from "../api";

const EMPTY_PERF: PerformanceItem = { name: "", amount: "", completed_at: "", proof: "" };
const EMPTY_PERSON: PersonItem = { name: "", role: "", cert_no: "", cert_expiry: "" };

export default function MaterialsPage() {
  const [data, setData] = useState<Materials>({ performances: [], personnel: [] });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .materials()
      .then((m) => setData({ performances: m.performances ?? [], personnel: m.personnel ?? [] }))
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, []);

  function patchPerf(index: number, key: keyof PerformanceItem, value: string) {
    setData((d) => {
      const rows = d.performances.map((row, i) => (i === index ? { ...row, [key]: value } : row));
      return { ...d, performances: rows };
    });
  }

  function patchPerson(index: number, key: keyof PersonItem, value: string) {
    setData((d) => {
      const rows = d.personnel.map((row, i) => (i === index ? { ...row, [key]: value } : row));
      return { ...d, personnel: rows };
    });
  }

  function removePerf(index: number) {
    setData((d) => ({ ...d, performances: d.performances.filter((_, i) => i !== index) }));
  }

  function removePerson(index: number) {
    setData((d) => ({ ...d, personnel: d.personnel.filter((_, i) => i !== index) }));
  }

  async function save() {
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const saved = await api.saveMaterials(data);
      setData({
        performances: saved.performances ?? [],
        personnel: saved.personnel ?? [],
      });
      setNote(
        `已保存 ${saved.stats?.performances ?? saved.performances.length} 条业绩、` +
          `${saved.stats?.personnel ?? saved.personnel.length} 名人员；` +
          `已重算 ${saved.rechecked ?? 0} 个项目的检查。`,
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>素材库</h1>
          <p className="muted">
            业绩和人员是跨项目复用的底稿，只用于核对 R10 业绩数量、R11 人员证书；不会自动写进正文。
          </p>
        </div>
        <button className="primary" disabled={saving || loading} onClick={() => void save()}>
          {saving ? "保存并重算…" : "保存并重算"}
        </button>
      </header>

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <section className="panel">
        <header className="panel-head">
          <div>
            <h2>业绩</h2>
            <p className="muted small">R10 只统计“项目名称 + 证明材料”齐全的记录；金额和完成日期用于人工复核。</p>
          </div>
          <button
            className="ghost"
            onClick={() =>
              setData((d) => ({ ...d, performances: [...d.performances, { ...EMPTY_PERF }] }))
            }
          >
            添加业绩
          </button>
        </header>
        {loading ? (
          <p className="empty">加载中…</p>
        ) : data.performances.length === 0 ? (
          <p className="empty">还没有业绩记录。点右上角「添加业绩」，至少录入项目名称和证明材料。</p>
        ) : (
          <table className="table material-table">
            <thead>
              <tr>
                <th>项目名称</th>
                <th style={{ width: 150 }}>合同金额</th>
                <th style={{ width: 140 }}>完成日期</th>
                <th>证明材料</th>
                <th style={{ width: 70 }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {data.performances.map((row, index) => (
                <tr key={index}>
                  <td>
                    <input
                      value={row.name}
                      placeholder="如：某某单位职工服务项目"
                      onChange={(e) => patchPerf(index, "name", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      value={row.amount}
                      placeholder="如 120 万元"
                      onChange={(e) => patchPerf(index, "amount", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      value={row.completed_at}
                      placeholder="2025-06-30"
                      onChange={(e) => patchPerf(index, "completed_at", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      value={row.proof}
                      placeholder="合同关键页 / 验收证明"
                      onChange={(e) => patchPerf(index, "proof", e.target.value)}
                    />
                  </td>
                  <td>
                    <button className="ghost small" onClick={() => removePerf(index)}>
                      删除
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <header className="panel-head">
          <div>
            <h2>人员</h2>
            <p className="muted small">
              R11 核对关键岗位是否齐全、证书编号是否填写、有效期是否已过；有效期请填 YYYY-MM-DD。
            </p>
          </div>
          <button
            className="ghost"
            onClick={() =>
              setData((d) => ({ ...d, personnel: [...d.personnel, { ...EMPTY_PERSON }] }))
            }
          >
            添加人员
          </button>
        </header>
        {loading ? (
          <p className="empty">加载中…</p>
        ) : data.personnel.length === 0 ? (
          <p className="empty">还没有人员记录。点右上角「添加人员」，至少录入姓名、岗位和证书编号。</p>
        ) : (
          <table className="table material-table">
            <thead>
              <tr>
                <th>姓名</th>
                <th style={{ width: 180 }}>岗位</th>
                <th>证书编号</th>
                <th style={{ width: 150 }}>有效期</th>
                <th style={{ width: 70 }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {data.personnel.map((row, index) => (
                <tr key={index}>
                  <td>
                    <input
                      value={row.name}
                      placeholder="张三"
                      onChange={(e) => patchPerson(index, "name", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      value={row.role}
                      placeholder="项目经理 / 技术负责人"
                      onChange={(e) => patchPerson(index, "role", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      value={row.cert_no}
                      placeholder="一级建造师 京 1234..."
                      onChange={(e) => patchPerson(index, "cert_no", e.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      value={row.cert_expiry}
                      placeholder="2028-12-31"
                      onChange={(e) => patchPerson(index, "cert_expiry", e.target.value)}
                    />
                  </td>
                  <td>
                    <button className="ghost small" onClick={() => removePerson(index)}>
                      删除
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <p className="muted small">
        素材库是全局底稿：保存后会重算所有已有产物的项目检查。正文里的业绩、证书仍需人工确认，不能拿素材库代替盖章材料。
      </p>
    </div>
  );
}
