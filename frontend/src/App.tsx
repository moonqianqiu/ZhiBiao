import { BrowserRouter, Link, Navigate, Route, Routes } from "react-router-dom";
import Bidder from "./pages/Bidder";
import BidCheck from "./pages/BidCheck";
import Check from "./pages/Check";
import Facts from "./pages/Facts";
import Home from "./pages/Home";
import MaterialsPage from "./pages/Materials";
import Outline from "./pages/Outline";
import Recycle from "./pages/Recycle";

export default function App() {
  return (
    <BrowserRouter>
      <div className="shell">
        <header className="topbar">
          <Link to="/" className="brand">
            智标
            <span>招投标文档智能处理</span>
          </Link>
          <nav>
            <Link to="/bidcheck">标书体检</Link>
            <Link to="/bidder">投标人资料</Link>
            <Link to="/materials">素材库</Link>
            <Link to="/recycle">回收站</Link>
            <a href="/api/docs" target="_blank" rel="noreferrer">
              API 文档
            </a>
          </nav>
        </header>
        <main>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/bidder" element={<Bidder />} />
            <Route path="/bidcheck" element={<BidCheck />} />
            <Route path="/materials" element={<MaterialsPage />} />
            <Route path="/recycle" element={<Recycle />} />
            <Route path="/tenders/:id" element={<Navigate to="facts" replace />} />
            <Route path="/tenders/:id/facts" element={<Facts />} />
            <Route path="/tenders/:id/outline" element={<Outline />} />
            <Route path="/tenders/:id/check" element={<Check />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  );
}
