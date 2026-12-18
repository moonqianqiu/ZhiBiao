import { useState } from "react";
import type { AuthStatus } from "../api";
import { api } from "../api";
import { IconLayers, IconLock } from "../components/Icons";

const ROLE_CARDS = [
  {
    role: "admin",
    label: "管理员",
    title: "账号治理与全局视图",
    text: "管理账号、角色与启停，查看全部项目、审计日志与按用户用量。",
  },
  {
    role: "editor",
    label: "编辑者",
    title: "自己的投标项目",
    text: "创建并维护自己的项目，完成上传、解析、生成、检查与导出。",
  },
  {
    role: "viewer",
    label: "只读访客",
    title: "只读查看与下载",
    text: "查看全部项目、检查结果与用量，支持下载，不能修改数据。",
  },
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
            <h2>登录后，你能做什么</h2>
            <p>不做多人协作编辑；账号只负责身份、项目归属与操作留痕。</p>
          </div>
          <div className="auth-side-steps" aria-label="平台能力">
            <span>读标自检</span>
            <span>素材回填</span>
            <span>合规检查</span>
            <span>标书体检</span>
          </div>
          <div className="auth-role-list">
            {ROLE_CARDS.map((item) => (
              <div className="auth-role-card" key={item.role}>
                <span className={`role-pill role-${item.role}`}>{item.label}</span>
                <div className="auth-role-body">
                  <strong>{item.title}</strong>
                  <p>{item.text}</p>
                </div>
              </div>
            ))}
          </div>
          <div className="auth-side-note">
            <span className="auth-note-mark" aria-hidden="true">
              本地
            </span>
            <div>
              <strong>账号与数据只保存在本机</strong>
              <p>密码使用 PBKDF2-SHA256 加盐哈希，会话保存在 httpOnly Cookie 中，不开放自助注册。</p>
            </div>
          </div>
          <div className="auth-side-foot">
            <span>本地账号</span>
            <span>按角色授权</span>
            <span>操作可追溯</span>
          </div>
        </aside>
      </div>
    </div>
  );
}