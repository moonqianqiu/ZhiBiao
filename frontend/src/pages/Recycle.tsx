import { useEffect, useState } from "react";
import { api, type RecycleBin } from "../api";
import { fmtBytes, fmtTime } from "../format";

export default function Recycle() {
  const [bin, setBin] = useState<RecycleBin>({ items: [], total_bytes: 0 });
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  async function load() {
    try {
      setBin(await api.recycleBin());
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function restore(id: string) {
    setError(null);
    setBusy(id);
    try {
      await api.restoreTender(id);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function purge(id: string, filename: string) {
    if (!window.confirm(`彻底删除「${filename}」？\n库里的章节、检查结果与磁盘上的 PDF、成品、模板会一起删掉，不可恢复。`)) {
      return;
    }
    setError(null);
    setBusy(id);
    try {
      await api.purgeTender(id);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function purgeAll() {
    if (!bin.items.length) return;
    if (!window.confirm(`清空回收站？共 ${bin.items.length} 个项目，将释放 ${fmtBytes(bin.total_bytes)}，不可恢复。`)) {
      return;
    }
    setError(null);
    setBusy("all");
    try {
      for (const item of bin.items) {
        await api.purgeTender(item.id);
      }
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="page">
      <section className="panel">
        <header className="panel-head">
          <div>
            <h2>回收站</h2>
            <small className="muted">
              这里的项目还占着磁盘：恢复后章节、台帐、成品都还在；彻底删除才会清掉文件。
            </small>
          </div>
          <div className="actions">
            <span className="muted">
              {bin.items.length} 项 · {fmtBytes(bin.total_bytes)}
            </span>
            <button className="ghost" onClick={() => void load()} disabled={busy !== null}>
              刷新
            </button>
            <button
              className="button danger"
              onClick={() => void purgeAll()}
              disabled={!bin.items.length || busy !== null}
            >
              清空回收站
            </button>
          </div>
        </header>

        {error && <div className="alert bad">{error}</div>}

        {bin.items.length === 0 ? (
          <p className="empty">回收站是空的。在首页对项目点「删除」会先放到这里。</p>
        ) : (
          <table className="table">
            <thead>
              <tr>
                <th>招标文件</th>
                <th className="num">页数</th>
                <th>删除时间</th>
                <th className="num">占用</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {bin.items.map((item) => (
                <tr key={item.id}>
                  <td className="file">{item.filename}</td>
                  <td className="num">{item.page_count || "—"}</td>
                  <td className="muted">{fmtTime(item.deleted_at)}</td>
                  <td className="num">{fmtBytes(item.size_bytes)}</td>
                  <td className="actions">
                    <button
                      className="link"
                      onClick={() => void restore(item.id)}
                      disabled={busy !== null}
                    >
                      {busy === item.id ? "处理中…" : "恢复"}
                    </button>
                    <button
                      className="link danger"
                      onClick={() => void purge(item.id, item.filename)}
                      disabled={busy !== null}
                    >
                      彻底删除
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
