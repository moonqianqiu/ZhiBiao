import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, type Tender } from "../api";
import { STATUS_TEXT, STATUS_TONE, fmtTime } from "../format";
import {
  IconChart,
  IconCode,
  IconDoc,
  IconExternal,
  IconLayers,
  IconShield,
  IconTrash,
  IconUser,
  IconUsers,
} from "../components/Icons";
import { useRole } from "../auth";

type Role = "admin" | "editor" | "viewer";
type Tone = "blue" | "green" | "violet" | "amber" | "teal" | "slate";

type Feature = {
  to?: string;
  href?: string;
  icon: ReactNode;
  title: string;
  desc: string;
  viewerDesc?: string;
  action: string;
  viewerAction?: string;
  roles: Role[];
  tone?: Tone;
  external?: boolean;
};

const PRIMARY_FEATURES: Feature[] = [
  {
    to: "/generate",
    icon: <IconDoc width={22} height={22} />,
    title: "标书生成",
    desc: "上传招标 PDF，选择 AI 辅助或全 AI 自动写标，集中管理全部写标项目。",
    action: "进入标书生成",
    viewerDesc: "查看标书生成项目，进入项目只读查看，下载已有成品。",
    viewerAction: "查看标书项目",
    roles: ["admin", "editor", "viewer"],
    tone: "blue",
  },
  {
    to: "/generate?tab=bidcheck",
    icon: <IconShield width={22} height={22} />,
    title: "标书体检",
    desc: "对已有 .docx 标书按同一套 24 条规则复核，可对照招标文件定位问题页码。",
    action: "体检已有标书",
    viewerDesc: "只读查看已有标书体检记录与问题清单。",
    viewerAction: "查看体检记录",
    roles: ["admin", "editor", "viewer"],
    tone: "green",
  },
];

const TOOL_FEATURES: Feature[] = [
  {
    to: "/bidder",
    icon: <IconUsers width={20} height={20} />,
    title: "投标人资料",
    desc: "维护企业信息、业绩人员、盖章模板与企业素材库，供写标和导出引用。",
    action: "管理资料",
    roles: ["admin", "editor"],
    tone: "blue",
  },
  {
    to: "/templates",
    icon: <IconLayers width={20} height={20} />,
    title: "模板管理",
    desc: "维护公司版式模板，可查看、复制并选用公开模板生成自己的标书。",
    action: "管理模板",
    roles: ["admin", "editor"],
    tone: "violet",
  },
  {
    to: "/recycle",
    icon: <IconTrash width={20} height={20} />,
    title: "回收站",
    desc: "找回已删除的标书项目、投标人资料与模板，也可在此彻底清理。",
    action: "打开回收站",
    roles: ["admin", "editor"],
    tone: "amber",
  },
  {
    to: "/monitor",
    icon: <IconChart width={20} height={20} />,
    title: "用量与审计",
    desc: "查看模型调用与 token 消耗，追溯上传、编辑、导出等关键操作记录。",
    action: "查看看板",
    roles: ["admin"],
    tone: "teal",
  },
  {
    to: "/users",
    icon: <IconUser width={20} height={20} />,
    title: "用户管理",
    desc: "管理本地账号与角色权限，控制管理员、编辑者和只读访客的访问范围。",
    action: "管理用户",
    roles: ["admin"],
    tone: "blue",
  },
  {
    href: "/docs",
    icon: <IconCode width={20} height={20} />,
    title: "API 文档",
    desc: "查看后端 REST 接口文档与在线调试入口，供开发与系统集成使用。",
    action: "打开接口文档",
    roles: ["admin"],
    tone: "slate",
    external: true,
  },
];

function FeatureCard({ item, isViewer }: { item: Feature; isViewer: boolean }) {
  const className = `home-feature${item.tone ? ` tone-${item.tone}` : ""}`;
  const content = (
    <>
      <span className="home-feature-icon" aria-hidden="true">
        {item.icon}
      </span>
      <div className="home-feature-body">
        <strong>{item.title}</strong>
        <p>{isViewer && item.viewerDesc ? item.viewerDesc : item.desc}</p>
        <span className="home-feature-link">
          {isViewer && item.viewerAction ? item.viewerAction : item.action}
          {item.external ? (
            <IconExternal width={13} height={13} />
          ) : (
            <span className="home-feature-arrow" aria-hidden="true">
              →
            </span>
          )}
        </span>
      </div>
    </>
  );
  if (item.href) {
    return (
      <a href={item.href} target="_blank" rel="noreferrer" className={className}>
        {content}
      </a>
    );
  }
  return (
    <Link to={item.to ?? "/"} className={className}>
      {content}
    </Link>
  );
}

export default function Home() {
  const { user, isViewer } = useRole();
  const role = user.role as Role;
  const primaryFeatures = PRIMARY_FEATURES.filter((item) => item.roles.includes(role));
  const toolFeatures = TOOL_FEATURES.filter((item) => item.roles.includes(role));
  const [tenders, setTenders] = useState<Tender[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .list()
      .then(setTenders)
      .catch((e) => setError((e as Error).message));
  }, []);

  const readyCount = tenders.filter((t) => t.status === "ready").length;
  const writingCount = tenders.filter((t) => t.counts.sections > 0 && t.status !== "ready").length;
  const recent = [...tenders]
    .sort((a, b) => (b.created_at || "").localeCompare(a.created_at || ""))
    .slice(0, 4);

  return (
    <div className="page home-page">
      <section className="home-welcome">
        <div className="home-welcome-copy">
          <p className="eyebrow">招投标文档智能处理平台</p>
          <h1>欢迎使用智标</h1>
          <p className="lede">
            从招标文件解读、标书生成到合规检查与导出，每一步都保留原文依据，过程可追踪、修改可回退。
          </p>
          <div className="home-actions">
            <Link className="button primary" to="/generate">
              {isViewer ? "查看标书项目" : "开始写标"}
            </Link>
            <Link className="button ghost" to="/generate?tab=bidcheck">
              {isViewer ? "查看体检记录" : "体检已有标书"}
            </Link>
          </div>
          {isViewer && (
            <p className="muted small home-readonly-note">当前为只读访客：可查看项目与已有成品，不能新建、修改或导出。</p>
          )}
        </div>
        <div className="home-stats" aria-label="项目概览">
          <div className="home-stat">
            <small>全部项目</small>
            <strong>{tenders.length}</strong>
          </div>
          <div className="home-stat">
            <small>编标中</small>
            <strong>{writingCount}</strong>
          </div>
          <div className="home-stat ok">
            <small>已就绪</small>
            <strong>{readyCount}</strong>
          </div>
        </div>
      </section>

      {error && <div className="alert bad">{error}</div>}

      <section className="home-features home-features-primary" aria-label="核心功能">
        {primaryFeatures.map((item) => (
          <FeatureCard item={item} isViewer={isViewer} key={item.title} />
        ))}
      </section>

      {toolFeatures.length > 0 && (
        <section className="home-tools" aria-label="工具与管理">
          <div className="home-tools-head">
            <h2>工具与管理</h2>
            <span>资料、模板、回收站与系统管理入口</span>
          </div>
          <div className="home-features home-features-tools">
            {toolFeatures.map((item) => (
              <FeatureCard item={item} isViewer={isViewer} key={item.title} />
            ))}
          </div>
        </section>
      )}

      <section className="panel home-recent">
        <header className="panel-head">
          <div>
            <h2>最近项目</h2>
            <p className="muted small">最多展示最近 4 个项目</p>
          </div>
          <Link className="ghost small button" to="/generate">
            全部项目
          </Link>
        </header>
        {recent.length === 0 ? (
          <div className="home-empty">
            <p className="empty">{isViewer ? "暂无可查看的标书项目。" : "还没有标书项目。"}</p>
            {!isViewer && (
              <Link className="button primary small" to="/generate">
                新建标书项目
              </Link>
            )}
          </div>
        ) : (
          <div className="home-recent-list">
            {recent.map((t) => (
              <Link to={`/tenders/${t.id}/overview`} className="home-recent-row" key={t.id}>
                <div className="home-recent-main">
                  <strong>{t.filename}</strong>
                  <small>
                    {t.counts.pages || "—"} 页 · {t.counts.sections || 0} 章 · 创建于 {fmtTime(t.created_at)}
                  </small>
                </div>
                <span className={`badge ${STATUS_TONE[t.status] ?? "muted"}`}>
                  {STATUS_TEXT[t.status] ?? t.status}
                </span>
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}