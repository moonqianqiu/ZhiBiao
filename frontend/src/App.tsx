import { BrowserRouter, Link, Navigate, NavLink, Route, Routes } from "react-router-dom";
import {
  IconChart,
  IconCode,
  IconExternal,
  IconHome,
  IconLayers,
  IconShield,
  IconTrash,
  IconUsers,
} from "./components/Icons";
import Bidder from "./pages/Bidder";
import BidCheck from "./pages/BidCheck";
import Check from "./pages/Check";
import Decision from "./pages/Decision";
import Facts from "./pages/Facts";
import Home from "./pages/Home";
import Monitor from "./pages/Monitor";
import Outline from "./pages/Outline";
import Recycle from "./pages/Recycle";

const navClass = ({ isActive }: { isActive: boolean }) => (isActive ? "nav-item active" : "nav-item");

export default function App() {
  return (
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
              <NavLink to="/bidcheck" className={navClass}>
                <IconShield width={16} height={16} />
                <span>标书体检</span>
              </NavLink>
              <NavLink to="/bidder" className={navClass}>
                <IconUsers width={16} height={16} />
                <span>投标人资料</span>
              </NavLink>
              <NavLink to="/monitor" className={navClass}>
                <IconChart width={16} height={16} />
                <span>用量与审计</span>
              </NavLink>
              <NavLink to="/recycle" className={navClass}>
                <IconTrash width={16} height={16} />
                <span>回收站</span>
              </NavLink>
            </nav>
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
          </div>
        </header>
        <main>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/bidder" element={<Bidder />} />
            <Route path="/bidcheck" element={<BidCheck />} />
            <Route path="/materials" element={<Navigate to="/bidder?tab=performances" replace />} />
            <Route path="/monitor" element={<Monitor />} />
            <Route path="/recycle" element={<Recycle />} />
            <Route path="/tenders/:id" element={<Navigate to="facts" replace />} />
            <Route path="/tenders/:id/facts" element={<Facts />} />
            <Route path="/tenders/:id/outline" element={<Outline />} />
            <Route path="/tenders/:id/check" element={<Check />} />
            <Route path="/tenders/:id/decision" element={<Decision />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  );
}
