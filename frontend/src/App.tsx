import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Link, Navigate, NavLink, Route, Routes, useParams } from "react-router-dom";
import type { AuthStatus } from "./api";
import { api } from "./api";
import { AuthProvider } from "./auth";
import {
  IconChart,
  IconCode,
  IconDoc,
  IconExternal,
  IconHome,
  IconLayers,
  IconTrash,
  IconUser,
  IconUsers,
} from "./components/Icons";
import Bidder from "./pages/Bidder";
import Check from "./pages/Check";
import Decision from "./pages/Decision";
import ExportPage from "./pages/Export";
import Facts from "./pages/Facts";
import Generate from "./pages/Generate";
import Home from "./pages/Home";
import Login from "./pages/Login";
import Monitor from "./pages/Monitor";
import Outline from "./pages/Outline";
import Recycle from "./pages/Recycle";
import Templates from "./pages/Templates";
import Users from "./pages/Users";
import ViewerTender from "./pages/ViewerTender";
import Workflow from "./pages/Workflow";

const navClass = ({ isActive }: { isActive: boolean }) => (isActive ? "nav-item active" : "nav-item");

function TenderRedirect({ to }: { to: string }) {
  const { id } = useParams();
  return <Navigate to={`/tenders/${id}/${to}`} replace />;
}

export default function App() {
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [bootError, setBootError] = useState<string | null>(null);
  const [pwdOpen, setPwdOpen] = useState(false);
  const [pwdCurrent, setPwdCurrent] = useState("");
  const [pwdNew, setPwdNew] = useState("");
  const [pwdConfirm, setPwdConfirm] = useState("");
  const [pwdError, setPwdError] = useState<string | null>(null);
  const [pwdBusy, setPwdBusy] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);

  const loadAuth = useCallback(() => {
    api
      .authStatus()
      .then((status) => {
        setAuth(status);
        setBootError(null);
      })
      .catch((err) => setBootError((err as Error).message));
  }, []);

  useEffect(() => {
    loadAuth();
    const onUnauthorized = () => loadAuth();
    window.addEventListener("zhibiao:unauthorized", onUnauthorized);
    return () => window.removeEventListener("zhibiao:unauthorized", onUnauthorized);
  }, [loadAuth]);

  useEffect(() => {
    if (!flash) return;
    const timer = window.setTimeout(() => setFlash(null), 3000);
    return () => window.clearTimeout(timer);
  }, [flash]);

  async function logout() {
    try {
      await api.logout();
    } catch {
      // 即使请求失败也回到登录页，避免卡在旧状态
    }
    setPwdOpen(false);
    setAuth({ initialized: true, authenticated: false, user: null });
  }

  function openPassword() {
    setPwdCurrent("");
    setPwdNew("");
    setPwdConfirm("");
    setPwdError(null);
    setPwdOpen(true);
  }

  async function submitPassword(e: React.FormEvent) {
    e.preventDefault();
    if (pwdNew !== pwdConfirm) {
      setPwdError("两次输入的新密码不一致");
      return;
    }
    setPwdBusy(true);
    setPwdError(null);
    try {
      const status = await api.changePassword({
        current_password: pwdCurrent,
        new_password: pwdNew,
      });
      setAuth(status);
      setPwdOpen(false);
      setFlash("密码已修改，其他设备上的旧会话已失效");
    } catch (err) {
      setPwdError((err as Error).message);
    } finally {
      setPwdBusy(false);
    }
  }

  if (!auth) {
    return (
      <div className="auth-page">
        <div className="auth-loading">
          <span className="brand-mark" aria-hidden="true">
            <IconLayers width={20} height={20} />
          </span>
          <strong>智标</strong>
          {bootError ? (
            <>
              <p className="auth-error">服务暂时不可用：{bootError}</p>
              <button type="button" className="ghost" onClick={loadAuth}>
                重新连接
              </button>
            </>
          ) : (
            <p>正在检查登录状态…</p>
          )}
        </div>
      </div>
    );
  }

  if (!auth.initialized) {
    return <Login mode="setup" onDone={setAuth} />;
  }

  if (!auth.authenticated || !auth.user) {
    return <Login mode="login" onDone={setAuth} />;
  }

  const user = auth.user;
  const isAdmin = user.role === "admin";
  const isViewer = user.role === "viewer";
  const canManageProfile = !isViewer;

  return (
    <AuthProvider value={user}>
      <BrowserRouter>
        <div className="shell">
        <header className="topbar">
          <Link to="/" className="brand">
            <span className="brand-mark" aria-hidden="true">
              <IconLayers width={20} height={20} />
            </span>
            <span className="brand-text">
              <strong>智标</strong>
              <small>招投标文档智能处理平台</small>
            </span>
          </Link>
          <div className="topbar-right">
            <nav className="main-nav" aria-label="主导航">
              <NavLink to="/" end className={navClass}>
                <IconHome width={16} height={16} />
                <span>首页</span>
              </NavLink>
              <NavLink to="/generate" className={navClass}>
                <IconDoc width={16} height={16} />
                <span>标书生成</span>
              </NavLink>
              {canManageProfile && (
                <>
                  <NavLink to="/bidder" className={navClass}>
                    <IconUsers width={16} height={16} />
                    <span>投标人资料</span>
                  </NavLink>
                  <NavLink to="/templates" className={navClass}>
                    <IconLayers width={16} height={16} />
                    <span>模板管理</span>
                  </NavLink>
                </>
              )}
              {isAdmin && (
                <>
                  <NavLink to="/monitor" className={navClass}>
                    <IconChart width={16} height={16} />
                    <span>用量与审计</span>
                  </NavLink>
                  <NavLink to="/users" className={navClass}>
                    <IconUser width={16} height={16} />
                    <span>用户管理</span>
                  </NavLink>
                </>
              )}
              {canManageProfile && (
                <NavLink to="/recycle" className={navClass}>
                  <IconTrash width={16} height={16} />
                  <span>回收站</span>
                </NavLink>
              )}
            </nav>
            {isAdmin && (
              <a
                className="docs-entry"
                href="/docs"
                target="_blank"
                rel="noreferrer"
                title="查看后端 REST 接口文档（新窗口打开）"
              >
                <IconCode width={18} height={18} />
                <span className="docs-entry-text">
                  <strong>API 文档</strong>
                  <small>开发接口</small>
                </span>
                <IconExternal width={14} height={14} className="docs-entry-arrow" />
              </a>
            )}
            <div className="user-menu" title={`${user.display_name || user.username}（${user.role_label}）`}>
              <span className="user-avatar" aria-hidden="true">
                {(user.display_name || user.username).slice(0, 1).toUpperCase()}
              </span>
              <button
                type="button"
                className="user-menu-text user-menu-name"
                onClick={openPassword}
                title="修改密码"
              >
                <strong>{user.display_name || user.username}</strong>
                <small className={`role-pill role-${user.role}`}>{user.role_label}</small>
              </button>
              <button type="button" className="ghost small user-logout" onClick={logout}>
                退出
              </button>
            </div>
          </div>
        </header>
        <main>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/generate" element={<Generate />} />
            <Route path="/bidder" element={canManageProfile ? <Bidder /> : <Navigate to="/" replace />} />
            <Route path="/templates" element={canManageProfile ? <Templates /> : <Navigate to="/" replace />} />
            <Route path="/bidcheck" element={<Navigate to="/generate?tab=bidcheck" replace />} />
            <Route path="/materials" element={canManageProfile ? <Navigate to="/bidder?tab=performances" replace /> : <Navigate to="/" replace />} />
            <Route path="/monitor" element={isAdmin ? <Monitor /> : <Navigate to="/" replace />} />
            <Route path="/recycle" element={canManageProfile ? <Recycle /> : <Navigate to="/" replace />} />
            <Route
              path="/users"
              element={isAdmin ? <Users currentUser={user} /> : <Navigate to="/" replace />}
            />
            <Route path="/tenders/:id" element={<TenderRedirect to="overview" />} />
            <Route path="/tenders/:id/overview" element={isViewer ? <ViewerTender /> : <Decision />} />
            <Route path="/tenders/:id/decision" element={<TenderRedirect to="overview" />} />
            <Route path="/tenders/:id/facts" element={isViewer ? <ViewerTender /> : <Facts />} />
            <Route path="/tenders/:id/outline" element={isViewer ? <ViewerTender /> : <Outline />} />
            <Route path="/tenders/:id/workflow" element={isViewer ? <ViewerTender /> : <Workflow />} />
            <Route path="/tenders/:id/check" element={isViewer ? <ViewerTender /> : <Check />} />
            <Route path="/tenders/:id/export" element={isViewer ? <ViewerTender /> : <ExportPage />} />
            <Route path="/tenders/:id/documents" element={<TenderRedirect to="facts?tab=documents" />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
        {flash && (
          <div className="app-toast" role="status">
            {flash}
          </div>
        )}
        {pwdOpen && (
          <div className="modal-backdrop" role="presentation" onMouseDown={() => setPwdOpen(false)}>
            <div
              className="modal-card"
              role="dialog"
              aria-modal="true"
              aria-label="修改密码"
              onMouseDown={(e) => e.stopPropagation()}
            >
              <div className="modal-head">
                <div>
                  <p className="eyebrow">账号安全</p>
                  <h3>修改密码</h3>
                </div>
                <button type="button" className="ghost small" onClick={() => setPwdOpen(false)}>
                  关闭
                </button>
              </div>
              <form className="users-edit-form" onSubmit={submitPassword}>
                <label>
                  <span>当前密码</span>
                  <input
                    type="password"
                    required
                    autoComplete="current-password"
                    value={pwdCurrent}
                    onChange={(e) => setPwdCurrent(e.target.value)}
                  />
                </label>
                <label>
                  <span>新密码（至少 8 位）</span>
                  <input
                    type="password"
                    required
                    minLength={8}
                    maxLength={128}
                    autoComplete="new-password"
                    value={pwdNew}
                    onChange={(e) => setPwdNew(e.target.value)}
                  />
                </label>
                <label>
                  <span>确认新密码</span>
                  <input
                    type="password"
                    required
                    minLength={8}
                    maxLength={128}
                    autoComplete="new-password"
                    value={pwdConfirm}
                    onChange={(e) => setPwdConfirm(e.target.value)}
                  />
                </label>
                {pwdError && <div className="auth-error" role="alert">{pwdError}</div>}
                <div className="modal-actions">
                  <button type="button" className="ghost" onClick={() => setPwdOpen(false)}>
                    取消
                  </button>
                  <button className="primary" type="submit" disabled={pwdBusy}>
                    {pwdBusy ? "保存中…" : "确认修改"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}
        </div>
      </BrowserRouter>
    </AuthProvider>
  );
}