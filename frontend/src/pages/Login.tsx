import { useState } from "react";
import type { AuthStatus } from "../api";
import { api } from "../api";
import { IconLayers, IconLock } from "../components/Icons";

const ROLE_CARDS = [
  { role: "admin", label: "管理员", text: "管理账号与角色，可查看全部项目、审计和用量" },
  { role: "editor", label: "编辑者", text: "创建自己的项目，上传、生成、检查与导出" },
  { role: "viewer", label: "只读访客", text: "查看项目、检查结果与用量，不能修改数据" },
];

export default function Login({
  mode,
  onDone,
}: {
  mode: "setup" | "login";
  onDone: (status: AuthStatus) => void;
}) {
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isSetup = mode === "setup";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (isSetup && password !== confirm) {
      setError("两次输入的密码不一致");
      return;
    }
    setBusy(true);
    try {
      const status = isSetup
        ? await api.bootstrap({ username, password, display_name: displayName })
        : await api.login({ username, password });
      onDone(status);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-page">
      <div className="auth-shell">
        <section className="auth-card">
          <div className="auth-brand">
            <span className="brand-mark" aria-hidden="true">
              <IconLayers width={20} height={20} />
            </span>
            <span className="brand-text">
              <strong>智标</strong>
              <small>招投标文档智能处理平台</small>
            </span>
          </div>
          <p className="eyebrow">{isSetup ? "首次启动 · 本地初始化" : "本地账号登录"}</p>
          <h1>{isSetup ? "创建管理员账号" : "欢迎回来"}</h1>
          <p className="auth-lede">
            {isSetup
              ? "第一次使用先初始化一个管理员账号。账号只保存在本机数据库，不开放自助注册。"
              : "登录后按角色展示可操作的项目与功能，所有关键动作都会记入审计日志。"}
          </p>
          <form className="auth-form" onSubmit={submit}>
            <label>
              <span>用户名</span>
              <input
                name="username"
                autoComplete="username"
                autoFocus
                required
                minLength={2}
                maxLength={32}
                placeholder="如 admin"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
              />
            </label>
            {isSetup && (
              <label>
                <span>显示名称（可选）</span>
                <input
                  name="display_name"
                  maxLength={60}
                  placeholder="如 系统管理员"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                />
              </label>
            )}
            <label>
              <span>密码</span>
              <input
                name="password"
                type="password"
                autoComplete={isSetup ? "new-password" : "current-password"}
                required
                minLength={isSetup ? 8 : undefined}
                maxLength={128}
                placeholder={isSetup ? "至少 8 位" : "输入登录密码"}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            {isSetup && (
              <label>
                <span>确认密码</span>
                <input
                  name="confirm"
                  type="password"
                  autoComplete="new-password"
                  required
                  minLength={8}
                  maxLength={128}
                  placeholder="再输入一次密码"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                />
              </label>
            )}
            {error && <div className="auth-error" role="alert">{error}</div>}
            <button className="primary auth-submit" type="submit" disabled={busy}>
              <IconLock width={16} height={16} />
              {busy ? "请稍候…" : isSetup ? "创建管理员并进入" : "登录"}
            </button>
          </form>
          <p className="auth-hint">
            {isSetup
              ? "初始化完成后，管理员可以在「用户管理」里添加编辑者与只读访客。"
              : "账号由管理员在系统内创建；忘记密码可由管理员重置，或用命令行 user reset-password。"}
          </p>
        </section>

        <aside className="auth-side">
          <div className="auth-side-head">
            <span className="auth-badge">本地账号 · 三档角色</span>
            <h2>一个平台，三种权限边界</h2>
            <p>不做多人协作编辑；账号只负责身份、项目归属与操作留痕。</p>
          </div>
          <div className="auth-role-list">
            {ROLE_CARDS.map((item) => (
              <div className="auth-role-card" key={item.role}>
                <span className={`role-pill role-${item.role}`}>{item.label}</span>
                <p>{item.text}</p>
              </div>
            ))}
          </div>
          <div className="auth-side-foot">
            <span>会话保存在本地</span>
            <span>httpOnly Cookie</span>
            <span>审计记录实际操作人</span>
          </div>
        </aside>
      </div>
    </div>
  );
}