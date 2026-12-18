import { useEffect, useMemo, useState } from "react";
import type { User } from "../api";
import { api } from "../api";
import { fmtTime } from "../format";
import { IconUser } from "../components/Icons";

const ROLE_LABELS: Record<string, string> = {
  admin: "管理员",
  editor: "编辑者",
  viewer: "只读访客",
};

const ROLE_HINTS: Record<string, string> = {
  admin: "管理账号、系统与全部项目",
  editor: "创建并编辑自己的项目",
  viewer: "只读查看与下载",
};

export default function Users({ currentUser }: { currentUser: User }) {
  const [users, setUsers] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState("editor");
  const [creating, setCreating] = useState(false);

  const [editing, setEditing] = useState<User | null>(null);
  const [editName, setEditName] = useState("");
  const [editRole, setEditRole] = useState("editor");
  const [editActive, setEditActive] = useState(true);
  const [editPassword, setEditPassword] = useState("");
  const [saving, setSaving] = useState(false);

  async function reload() {
    setLoading(true);
    try {
      setUsers(await api.users());
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    reload();
  }, []);

  const counts = useMemo(() => {
    const total = users.length;
    const active = users.filter((u) => u.is_active).length;
    const admins = users.filter((u) => u.role === "admin" && u.is_active).length;
    return { total, active, admins };
  }, [users]);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setCreating(true);
    try {
      const user = await api.createUser({ username, password, display_name: displayName, role });
      setNotice(`已创建用户「${user.display_name || user.username}」`);
      setUsername("");
      setDisplayName("");
      setPassword("");
      setRole("editor");
      await reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setCreating(false);
    }
  }

  function openEdit(user: User) {
    setEditing(user);
    setEditName(user.display_name || user.username);
    setEditRole(user.role);
    setEditActive(user.is_active);
    setEditPassword("");
    setError(null);
    setNotice(null);
  }

  async function saveEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editing) return;
    setError(null);
    setSaving(true);
    try {
      const updated = await api.updateUser(editing.id, {
        display_name: editName,
        role: editRole,
        is_active: editActive,
        ...(editPassword ? { password: editPassword } : {}),
      });
      setNotice(`已更新用户「${updated.display_name || updated.username}」`);
      setEditing(null);
      await reload();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function toggleActive(user: User) {
    setError(null);
    setNotice(null);
    try {
      const updated = await api.updateUser(user.id, { is_active: !user.is_active });
      setNotice(`${updated.display_name || updated.username} 已${updated.is_active ? "启用" : "停用"}`);
      await reload();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function remove(user: User) {
    if (!window.confirm(`确认删除用户「${user.display_name || user.username}」？其名下项目会转为未归属，历史审计保留。`)) {
      return;
    }
    setError(null);
    setNotice(null);
    try {
      await api.deleteUser(user.id);
      setNotice(`已删除用户「${user.display_name || user.username}」`);
      await reload();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <div className="page users-page">
      <header className="page-head">
        <div>
          <p className="eyebrow">系统管理 · 本地账号</p>
          <h1>用户管理</h1>
          <p className="lede">
            管理员可以创建本地账号并分配角色。账号只用于身份识别、项目归属和操作留痕，不包含多人协作编辑。
          </p>
        </div>
        <div className="users-stats">
          <div className="users-stat">
            <span>账号总数</span>
            <strong>{counts.total}</strong>
          </div>
          <div className="users-stat">
            <span>启用中</span>
            <strong>{counts.active}</strong>
          </div>
          <div className="users-stat">
            <span>管理员</span>
            <strong>{counts.admins}</strong>
          </div>
        </div>
      </header>

      {error && <div className="alert bad">{error}</div>}
      {notice && <div className="alert ok">{notice}</div>}

      <section className="panel users-create-panel">
        <div className="panel-head">
          <div>
            <h2>新建账号</h2>
            <small className="muted">不开放自助注册；初始管理员由首次启动引导或命令行创建</small>
          </div>
        </div>
        <form className="users-create-form" onSubmit={create}>
          <label>
            <span>用户名</span>
            <input
              required
              minLength={2}
              maxLength={32}
              placeholder="字母/数字/_.-"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>
          <label>
            <span>显示名称</span>
            <input
              maxLength={60}
              placeholder="选填，如 商务经理"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
            />
          </label>
          <label>
            <span>初始密码</span>
            <input
              required
              type="password"
              minLength={8}
              maxLength={128}
              placeholder="至少 8 位"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <label>
            <span>角色</span>
            <select value={role} onChange={(e) => setRole(e.target.value)}>
              {Object.entries(ROLE_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <button className="primary" type="submit" disabled={creating}>
            {creating ? "创建中…" : "创建账号"}
          </button>
        </form>
        <p className="users-role-hint">
          {Object.entries(ROLE_HINTS).map(([key, hint]) => (
            <span key={key}>
              <b>{ROLE_LABELS[key]}</b>：{hint}
            </span>
          ))}
        </p>
      </section>

      <section className="panel users-list-panel">
        <div className="panel-head">
          <h2>账号列表</h2>
          <small className="muted">{loading ? "加载中…" : `${users.length} 个账号`}</small>
        </div>
        {users.length === 0 && !loading ? (
          <div className="monitor-empty">还没有账号</div>
        ) : (
          <div className="monitor-table-wrap">
            <table className="monitor-table users-table">
              <thead>
                <tr>
                  <th>账号</th>
                  <th>角色</th>
                  <th>状态</th>
                  <th>最近登录</th>
                  <th>创建时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {users.map((user) => {
                  const isSelf = user.id === currentUser.id;
                  return (
                    <tr key={user.id}>
                      <td>
                        <div className="user-cell">
                          <span className="user-avatar" aria-hidden="true">
                            {(user.display_name || user.username).slice(0, 1).toUpperCase()}
                          </span>
                          <div>
                            <strong>{user.display_name || user.username}</strong>
                            <small>
                              @{user.username}
                              {isSelf ? " · 当前账号" : ""}
                            </small>
                          </div>
                        </div>
                      </td>
                      <td>
                        <span className={`role-pill role-${user.role}`}>
                          {ROLE_LABELS[user.role] || user.role}
                        </span>
                      </td>
                      <td>
                        <span className={`monitor-badge ${user.is_active ? "ok" : "bad"}`}>
                          {user.is_active ? "启用" : "停用"}
                        </span>
                      </td>
                      <td className="nowrap">{user.last_login_at ? fmtTime(user.last_login_at) : "-"}</td>
                      <td className="nowrap">{user.created_at ? fmtTime(user.created_at) : "-"}</td>
                      <td>
                        <div className="users-row-actions">
                          <button type="button" className="ghost small" onClick={() => openEdit(user)}>
                            编辑
                          </button>
                          <button
                            type="button"
                            className="ghost small"
                            disabled={isSelf}
                            title={isSelf ? "不能停用当前登录账号" : undefined}
                            onClick={() => toggleActive(user)}
                          >
                            {user.is_active ? "停用" : "启用"}
                          </button>
                          <button
                            type="button"
                            className="ghost small danger"
                            disabled={isSelf}
                            title={isSelf ? "不能删除当前登录账号" : undefined}
                            onClick={() => remove(user)}
                          >
                            删除
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {editing && (
        <div className="modal-backdrop" role="presentation" onMouseDown={() => setEditing(null)}>
          <div
            className="modal-card users-edit-modal"
            role="dialog"
            aria-modal="true"
            aria-label="编辑用户"
            onMouseDown={(e) => e.stopPropagation()}
          >
            <div className="modal-head">
              <div>
                <p className="eyebrow">编辑账号</p>
                <h3>@{editing.username}</h3>
              </div>
              <button type="button" className="ghost small" onClick={() => setEditing(null)}>
                关闭
              </button>
            </div>
            <form className="users-edit-form" onSubmit={saveEdit}>
              <label>
                <span>显示名称</span>
                <input maxLength={60} value={editName} onChange={(e) => setEditName(e.target.value)} />
              </label>
              <label>
                <span>角色</span>
                <select
                  value={editRole}
                  disabled={editing.id === currentUser.id}
                  onChange={(e) => setEditRole(e.target.value)}
                >
                  {Object.entries(ROLE_LABELS).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              <label className="users-checkbox">
                <input
                  type="checkbox"
                  checked={editActive}
                  disabled={editing.id === currentUser.id}
                  onChange={(e) => setEditActive(e.target.checked)}
                />
                <span>启用账号（停用后无法登录，已有会话立即失效）</span>
              </label>
              <label>
                <span>重置密码（留空则不修改）</span>
                <input
                  type="password"
                  minLength={8}
                  maxLength={128}
                  autoComplete="new-password"
                  placeholder="至少 8 位"
                  value={editPassword}
                  onChange={(e) => setEditPassword(e.target.value)}
                />
              </label>
              <p className="users-edit-hint">
                <IconUser width={14} height={14} /> 编辑者可以看到并创建自己的项目，历史未归属项目对其可见。
              </p>
              <div className="modal-actions">
                <button type="button" className="ghost" onClick={() => setEditing(null)}>
                  取消
                </button>
                <button className="primary" type="submit" disabled={saving}>
                  {saving ? "保存中…" : "保存修改"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}