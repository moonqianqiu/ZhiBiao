import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type BidderProfile, type Materials, type PerformanceItem, type PersonItem } from "../api";
import Donut from "../components/Donut";
import { IconBook, IconFolder, IconLayers, IconSpark, IconStamp, IconUsers } from "../components/Icons";
import { fmtTime } from "../format";
import KnowledgeTab from "./KnowledgeTab";

const EMPTY_PROFILE: BidderProfile = {
  company_name: "",
  credit_code: "",
  legal_rep: "",
  address: "",
  bank_name: "",
  bank_account: "",
  phone: "",
  email: "",
  company_type: "",
  registered_capital: "",
  established_at: "",
  business_scope: "",
  small_enterprise_type: "",
  qualification: "",
  qualification_no: "",
  qualification_expiry: "",
  safety_cert_no: "",
  safety_cert_expiry: "",
  iso_cert: "",
  postal_code: "",
  bank_branch_no: "",
  office_address: "",
  authorized_rep: "",
  contact_person: "",
  employees: "",
  annual_revenue: "",
  total_assets: "",
  industry: "",
  product_name: "",
  manufacturer: "",
  factory_address: "",
  component_cost_ratio: "",
  key_component: "",
  key_process: "",
  product_cost_ratio: "",
  disabled_welfare_unit: "",
  stamps: [],
  extra: {},
};

const EMPTY_PERF: PerformanceItem = { name: "", amount: "", completed_at: "", proof: "" };
const EMPTY_PERSON: PersonItem = { name: "", role: "", cert_no: "", cert_expiry: "" };

const STAMP_KINDS: Array<{ kind: string; label: string; hint: string }> = [
  { kind: "company_seal", label: "企业公章", hint: "用于“投标人（盖章）”落款" },
  { kind: "legal_rep_seal", label: "法定代表人章", hint: "用于“法定代表人（签章）”落款" },
  { kind: "authorized_sign", label: "授权代表签字", hint: "用于“授权代表（签字）”落款" },
];

type FieldKey = Exclude<keyof BidderProfile, "extra" | "updated_at" | "stamps">;
type Tab = "profile" | "performances" | "personnel" | "stamps" | "knowledge";

interface FieldDef {
  key: FieldKey;
  label: string;
  hint: string;
  span?: 1 | 2 | 3;
  textarea?: boolean;
  list?: string[];
}

interface FieldGroup {
  title: string;
  desc: string;
  fields: FieldDef[];
}

const FIELD_GROUPS: FieldGroup[] = [
  {
    title: "企业概况",
    desc: "营业执照与工商登记信息",
    fields: [
      { key: "company_name", label: "单位名称", hint: "与营业执照完全一致", span: 2 },
      { key: "credit_code", label: "统一社会信用代码", hint: "18 位信用代码" },
      { key: "company_type", label: "企业类型", hint: "如：有限责任公司", list: ["有限责任公司", "股份有限公司", "国有企业", "民营企业", "其他"] },
      { key: "registered_capital", label: "注册资本", hint: "如：1000 万元" },
      { key: "established_at", label: "成立日期", hint: "YYYY-MM-DD" },
      { key: "address", label: "注册地址", hint: "营业执照住所", span: 2 },
      { key: "postal_code", label: "邮政编码", hint: "6 位邮编" },
      { key: "office_address", label: "办公地址", hint: "实际办公或通讯地址", span: 2 },
      { key: "business_scope", label: "经营范围", hint: "按营业执照摘录核心经营范围", span: 3, textarea: true },
    ],
  },
  {
    title: "资质与体系认证",
    desc: "企业资质与体系认证",
    fields: [
      { key: "qualification", label: "资质类别及等级", hint: "如：环保工程专业承包三级", span: 2 },
      { key: "qualification_no", label: "资质证书编号", hint: "资质证书上的编号" },
      { key: "qualification_expiry", label: "资质有效期", hint: "YYYY-MM-DD 或 长期有效" },
      { key: "safety_cert_no", label: "安全生产许可证编号", hint: "（京）JZ 安许证字…", span: 2 },
      { key: "safety_cert_expiry", label: "安全生产许可证有效期", hint: "YYYY-MM-DD" },
      { key: "iso_cert", label: "体系认证", hint: "如：ISO 9001 / ISO 14001 / ISO 45001", span: 3 },
    ],
  },
  {
    title: "账户、授权与联系人",
    desc: "开户、授权与联系人信息",
    fields: [
      { key: "bank_name", label: "开户银行", hint: "如：中国工商银行北京示例支行", span: 2 },
      { key: "bank_account", label: "银行账号", hint: "对公账号" },
      { key: "bank_branch_no", label: "开户行联行号", hint: "12 位联行号" },
      { key: "legal_rep", label: "法定代表人", hint: "与营业执照一致；签字仍需手写" },
      { key: "authorized_rep", label: "授权代表 / 委托代理人", hint: "授权委托书中的受托人姓名" },
      { key: "contact_person", label: "联系人", hint: "项目或投标联系人" },
      { key: "phone", label: "联系电话", hint: "座机或手机" },
      { key: "email", label: "电子邮箱", hint: "用于澄清与通知" },
    ],
  },
  {
    title: "声明函与产品信息",
    desc: "中小企业声明、本国产品与成本占比",
    fields: [
      { key: "small_enterprise_type", label: "中小企业类型", hint: "用于中小企业声明函", list: ["大型企业", "中型企业", "小型企业", "微型企业", "非中小企业"] },
      { key: "employees", label: "从业人员", hint: "上一年度从业人员数量" },
      { key: "annual_revenue", label: "营业收入", hint: "如：2800 万元" },
      { key: "total_assets", label: "资产总额", hint: "如：1950 万元" },
      { key: "industry", label: "所属行业", hint: "如：商务服务业" },
      { key: "product_name", label: "主要产品 / 服务", hint: "如：职工会员普惠服务", span: 2 },
      { key: "manufacturer", label: "生产厂名称", hint: "货物制造商名称", span: 2 },
      { key: "factory_address", label: "生产厂址", hint: "生产厂注册地址", span: 2 },
      { key: "product_cost_ratio", label: "产品成本占比", hint: "如：100%" },
      { key: "disabled_welfare_unit", label: "残疾人福利性单位", hint: "填「是」或「否」，用于声明函自动勾选", list: ["否", "是"] },
      { key: "component_cost_ratio", label: "境内组件成本占比", hint: "如：85%" },
      { key: "key_component", label: "关键组件", hint: "如：普惠服务管理系统" },
      { key: "key_process", label: "关键工序", hint: "如：活动策划、现场执行" },
    ],
  },
];

const ALL_FIELDS = FIELD_GROUPS.flatMap((g) => g.fields);

const TABS: Array<{ key: Tab; label: string; desc: string; icon: ReactNode }> = [
  { key: "profile", label: "基本信息", desc: "企业概况与资质证照", icon: <IconLayers width={16} height={16} /> },
  { key: "performances", label: "业绩", desc: "业绩核对底稿", icon: <IconFolder width={16} height={16} /> },
  { key: "personnel", label: "人员", desc: "人员证书底稿", icon: <IconUsers width={16} height={16} /> },
  { key: "stamps", label: "盖章模板", desc: "印章与签字图片", icon: <IconStamp width={16} height={16} /> },
  { key: "knowledge", label: "素材库", desc: "写作引用素材", icon: <IconBook width={16} height={16} /> },
];

const KEY_ROLES = ["项目经理", "技术负责人", "安全管理人员"];

function perfStatus(p: PerformanceItem): { label: string; cls: string } {
  if (p.name.trim() && p.proof.trim()) return { label: "材料齐全", cls: "ok" };
  if (p.name.trim() || p.proof.trim()) return { label: "待补全", cls: "warn" };
  return { label: "未填写", cls: "muted" };
}

function certStatus(expiry: string): { label: string; cls: string } {
  const raw = expiry.trim();
  if (!raw) return { label: "缺有效期", cls: "warn" };
  const d = new Date(`${raw.replaceAll("/", "-")}T00:00:00`);
  if (Number.isNaN(d.getTime())) return { label: "格式待核", cls: "warn" };
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  if (d < today) return { label: "已过期", cls: "bad" };
  const days = Math.ceil((d.getTime() - today.getTime()) / 86400000);
  if (days <= 90) return { label: `${days} 天后到期`, cls: "warn" };
  return { label: "在有效期内", cls: "ok" };
}

export default function Bidder() {
  const [profile, setProfile] = useState<BidderProfile>(EMPTY_PROFILE);
  const [materials, setMaterials] = useState<Materials>({ performances: [], personnel: [] });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState<string | null>(null);
  const [profileDirty, setProfileDirty] = useState(false);
  const [materialsDirty, setMaterialsDirty] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [knowledgeCount, setKnowledgeCount] = useState<number | null>(null);
  const [searchParams, setSearchParams] = useSearchParams();
  const tabParam = searchParams.get("tab");
  const tab: Tab =
    tabParam === "performances" || tabParam === "personnel" || tabParam === "stamps" || tabParam === "knowledge"
      ? tabParam
      : "profile";

  useEffect(() => {
    let alive = true;
    api.knowledgeDocs()
      .then((list) => alive && setKnowledgeCount(list.length))
      .catch(() => undefined);
    Promise.all([api.bidder(), api.materials()])
      .then(([p, m]) => {
        if (!alive) return;
        setProfile({ ...EMPTY_PROFILE, ...p, stamps: p.stamps ?? [], extra: p.extra ?? {} });
        setMaterials({ performances: m.performances ?? [], personnel: m.personnel ?? [] });
      })
      .catch((e) => alive && setError((e as Error).message))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, []);

  const completeness = useMemo(() => {
    const filled = ALL_FIELDS.filter((f) => String(profile[f.key] ?? "").trim().length > 0).length;
    return { filled, total: ALL_FIELDS.length, percent: Math.round((filled / ALL_FIELDS.length) * 100) };
  }, [profile]);

  const validPerformances = materials.performances.filter((p) => p.name.trim() && p.proof.trim()).length;
  const keyRoleCount = KEY_ROLES.filter((role) =>
    materials.personnel.some((p) => (p.role || "").includes(role) && (p.cert_no || "").trim()),
  ).length;

  function setTab(next: Tab) {
    setNote(null);
    setError(null);
    if (next === "profile") setSearchParams({});
    else setSearchParams({ tab: next });
  }

  function patchProfile(key: FieldKey, value: string) {
    setProfile((p) => ({ ...p, [key]: value }));
    setProfileDirty(true);
  }

  function patchPerf(index: number, key: keyof PerformanceItem, value: string) {
    setMaterials((d) => ({
      ...d,
      performances: d.performances.map((row, i) => (i === index ? { ...row, [key]: value } : row)),
    }));
    setMaterialsDirty(true);
  }

  function patchPerson(index: number, key: keyof PersonItem, value: string) {
    setMaterials((d) => ({
      ...d,
      personnel: d.personnel.map((row, i) => (i === index ? { ...row, [key]: value } : row)),
    }));
    setMaterialsDirty(true);
  }

  function removePerf(index: number) {
    setMaterials((d) => ({ ...d, performances: d.performances.filter((_, i) => i !== index) }));
    setMaterialsDirty(true);
  }

  function removePerson(index: number) {
    setMaterials((d) => ({ ...d, personnel: d.personnel.filter((_, i) => i !== index) }));
    setMaterialsDirty(true);
  }

  async function uploadStamp(kind: string, file: File) {
    setUploading(kind);
    setError(null);
    setNote(null);
    try {
      const stamps = await api.uploadStamp(kind, file);
      setProfile((p) => ({ ...p, stamps }));
      setNote("盖章模板已保存，导出时自动套用到对应落款。");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(null);
    }
  }

  async function removeStamp(id: string) {
    setUploading(id);
    setError(null);
    setNote(null);
    try {
      const stamps = await api.deleteStamp(id);
      setProfile((p) => ({ ...p, stamps }));
      setNote("盖章模板已移除。");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(null);
    }
  }

  async function save() {
    if (saving) return;
    if (!profileDirty && !materialsDirty) {
      setNote("当前没有需要保存的修改。");
      return;
    }
    setSaving(true);
    setError(null);
    setNote(null);
    let profileSaved = false;
    const notes: string[] = [];
    try {
      if (profileDirty) {
        const saved = await api.saveBidder({ ...profile, extra: profile.extra ?? {} });
        setProfile({ ...EMPTY_PROFILE, ...saved, stamps: saved.stamps ?? [], extra: saved.extra ?? profile.extra ?? {} });
        setProfileDirty(false);
        profileSaved = true;
        notes.push("基本信息已保存");
      }
      if (materialsDirty) {
        const saved = await api.saveMaterials(materials);
        setMaterials({
          performances: saved.performances ?? [],
          personnel: saved.personnel ?? [],
        });
        setMaterialsDirty(false);
        notes.push(
          `业绩与人员已保存（${saved.stats?.performances ?? saved.performances.length} 条业绩、` +
            `${saved.stats?.personnel ?? saved.personnel.length} 名人员），` +
            `已重算 ${saved.rechecked ?? 0} 个项目的检查`,
        );
      }
      setNote(`${notes.join("；")}。`);
    } catch (e) {
      const msg = (e as Error).message;
      setError(msg);
      if (profileSaved) setNote("基本信息已保存；业绩与人员保存失败，请重试。");
    } finally {
      setSaving(false);
    }
  }

  const dirty = profileDirty || materialsDirty;

  return (
    <div className="page bidder-page">
      <header className="page-head bidder-head">
        <div>
          <p className="eyebrow">企业资料库 · 全项目复用</p>
          <h1>投标人资料</h1>
        </div>
        <div className="bidder-save-box">
          <span className={`dirty-chip${dirty ? " on" : ""}`}>{dirty ? "有未保存修改" : "已同步"}</span>
          <button className="primary" disabled={saving || loading} onClick={() => void save()}>
            {saving ? "保存中…" : materialsDirty ? "保存并重算" : "保存修改"}
          </button>
        </div>
      </header>

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <div className="bidder-overview">
        <div className="ov-card bidder-ov-donut">
          <Donut
            size={72}
            thickness={8}
            center={`${completeness.percent}%`}
            sub="完整度"
            segments={[{ value: completeness.percent, color: "#2f5cff" }]}
          />
          <div>
            <span className="ov-label">资料完整度</span>
            <strong>
              {completeness.filled} <small>/ {completeness.total} 项</small>
            </strong>
            <small className="muted">
              {completeness.filled === completeness.total
                ? "资料已全部填写"
                : `还差 ${completeness.total - completeness.filled} 项可补全`}
            </small>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon">
            <IconFolder width={20} height={20} />
          </span>
          <div>
            <span className="ov-label">业绩底稿</span>
            <strong>
              {materials.performances.length} <small>条</small>
            </strong>
            <small className="muted">{validPerformances} 条材料齐全</small>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon">
            <IconUsers width={20} height={20} />
          </span>
          <div>
            <span className="ov-label">人员底稿</span>
            <strong>
              {materials.personnel.length} <small>名</small>
            </strong>
            <small className="muted">关键岗位 {keyRoleCount}/{KEY_ROLES.length} 配齐</small>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon">
            <IconSpark width={20} height={20} />
          </span>
          <div>
            <span className="ov-label">可回填字段</span>
            <strong>
              {ALL_FIELDS.length} <small>项</small>
            </strong>
            <small className="muted">更新于 {fmtTime(profile.updated_at ?? null)}</small>
          </div>
        </div>
        <div className="ov-card">
          <span className="ov-icon">
            <IconBook width={20} height={20} />
          </span>
          <div>
            <span className="ov-label">企业素材库</span>
            <strong>
              {knowledgeCount === null ? "—" : knowledgeCount} <small>份</small>
            </strong>
            <small className="muted">历史标书 / 方案 / 手册 / 案例</small>
          </div>
        </div>
      </div>

      <div className="bidder-tabs" role="tablist" aria-label="投标人资料分区">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={tab === t.key}
            className={`bidder-tab${tab === t.key ? " active" : ""}`}
            onClick={() => setTab(t.key)}
          >
            <span className="bidder-tab-icon">{t.icon}</span>
            <span>
              <strong>{t.label}</strong>
              <small>
                {t.desc} ·{" "}
                {t.key === "profile"
                  ? `${completeness.filled}/${completeness.total} 项`
                  : t.key === "performances"
                    ? `${materials.performances.length} 条`
                    : t.key === "personnel"
                      ? `${materials.personnel.length} 名`
                      : t.key === "stamps"
                        ? `${profile.stamps?.length ?? 0} 张`
                        : `${knowledgeCount ?? "—"} 份`}
              </small>
            </span>
          </button>
        ))}
      </div>

      {loading ? (
        <section className="panel">
          <p className="empty">加载中…</p>
        </section>
      ) : tab === "profile" ? (
        <div className="bidder-groups">
          {FIELD_GROUPS.map((group, gi) => (
            <section className="panel bidder-group" key={group.title}>
              <header className="panel-head">
                <div>
                  <h2>
                    <span className="group-no">0{gi + 1}</span>
                    {group.title}
                  </h2>
                  <p className="muted small">{group.desc}</p>
                </div>
              </header>
              <div className="profile-grid cols-3">
                {group.fields.map((f) => (
                  <label
                    className={`profile-field${f.span ? ` span-${f.span}` : ""}`}
                    key={f.key}
                  >
                    <span>{f.label}</span>
                    {f.textarea ? (
                      <textarea
                        rows={3}
                        value={String(profile[f.key] ?? "")}
                        placeholder={f.hint}
                        onChange={(e) => patchProfile(f.key, e.target.value)}
                      />
                    ) : (
                      <input
                        value={String(profile[f.key] ?? "")}
                        placeholder={f.hint}
                        list={f.list ? `list-${f.key}` : undefined}
                        onChange={(e) => patchProfile(f.key, e.target.value)}
                      />
                    )}
                    {f.list && (
                      <datalist id={`list-${f.key}`}>
                        {f.list.map((opt) => (
                          <option key={opt} value={opt} />
                        ))}
                      </datalist>
                    )}
                    <small>{f.hint}</small>
                  </label>
                ))}
              </div>
            </section>
          ))}
        </div>
      ) : tab === "performances" ? (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>
                <IconFolder width={18} height={18} /> 业绩底稿
              </h2>
              <p className="muted small">只统计“项目名称 + 证明材料”齐全的记录（R10）。</p>
            </div>
            <button
              className="ghost"
              onClick={() => {
                setMaterials((d) => ({
                  ...d,
                  performances: [...d.performances, { ...EMPTY_PERF }],
                }));
                setMaterialsDirty(true);
              }}
            >
              添加业绩
            </button>
          </header>
          {materials.performances.length === 0 ? (
            <p className="empty">还没有业绩记录，点右上角「添加业绩」。</p>
          ) : (
            <table className="table material-table">
              <thead>
                <tr>
                  <th style={{ width: 44 }}>#</th>
                  <th>项目名称</th>
                  <th style={{ width: 140 }}>合同金额</th>
                  <th style={{ width: 130 }}>完成日期</th>
                  <th>证明材料</th>
                  <th style={{ width: 100 }}>状态</th>
                  <th style={{ width: 64 }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {materials.performances.map((row, index) => {
                  const st = perfStatus(row);
                  return (
                    <tr key={index}>
                      <td className="num muted">{index + 1}</td>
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
                        <span className={`status-chip ${st.cls}`}>{st.label}</span>
                      </td>
                      <td>
                        <button className="ghost small" onClick={() => removePerf(index)}>
                          删除
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </section>
      ) : tab === "stamps" ? (
        <section className="panel stamp-panel">
          <header className="panel-head">
            <div>
              <h2>
                <IconStamp width={18} height={18} /> 盖章与签字模板
              </h2>
              <p className="muted small">上传透明底 PNG / JPG；同类型新图会替换旧图。</p>
            </div>
          </header>
          <div className="stamp-grid">
            {STAMP_KINDS.map((item) => {
              const stamp = (profile.stamps ?? []).find((s) => s.kind === item.kind);
              const busy = uploading === item.kind || (stamp ? uploading === stamp.id : false);
              return (
                <div className={`stamp-card${stamp ? " has" : ""}`} key={item.kind}>
                  <div className="stamp-preview">
                    {stamp ? (
                      <img src={api.stampImageUrl(stamp)} alt={stamp.name || item.label} />
                    ) : (
                      <IconStamp width={34} height={34} />
                    )}
                  </div>
                  <strong>{item.label}</strong>
                  <small className="muted">
                    {stamp ? `${stamp.name} · 高 ${stamp.height_cm} cm` : item.hint}
                  </small>
                  <div className="stamp-actions">
                    <label className={`ghost small stamp-upload${busy ? " disabled" : ""}`}>
                      {busy ? "处理中…" : stamp ? "替换图片" : "上传图片"}
                      <input
                        type="file"
                        accept="image/png,image/jpeg"
                        hidden
                        disabled={busy}
                        onChange={(e) => {
                          const file = e.target.files?.[0];
                          e.target.value = "";
                          if (file) void uploadStamp(item.kind, file);
                        }}
                      />
                    </label>
                    {stamp && (
                      <button
                        className="ghost small"
                        disabled={busy}
                        onClick={() => void removeStamp(stamp.id)}
                      >
                        移除
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
          <p className="stamp-note muted small">
            导出标书时按落款文字自动加入同段，不改动正文文字。建议使用透明底图片。
          </p>
        </section>
      ) : tab === "knowledge" ? (
        <KnowledgeTab onCountChange={setKnowledgeCount} />
      ) : (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>
                <IconUsers width={18} height={18} /> 人员底稿
              </h2>
              <p className="muted small">核对关键岗位、证书编号与有效期（R11）。</p>
            </div>
            <button
              className="ghost"
              onClick={() => {
                setMaterials((d) => ({
                  ...d,
                  personnel: [...d.personnel, { ...EMPTY_PERSON }],
                }));
                setMaterialsDirty(true);
              }}
            >
              添加人员
            </button>
          </header>
          {materials.personnel.length === 0 ? (
            <p className="empty">还没有人员记录，点右上角「添加人员」。</p>
          ) : (
            <table className="table material-table">
              <thead>
                <tr>
                  <th style={{ width: 44 }}>#</th>
                  <th>姓名</th>
                  <th style={{ width: 170 }}>岗位</th>
                  <th>证书编号</th>
                  <th style={{ width: 140 }}>有效期</th>
                  <th style={{ width: 118 }}>证书状态</th>
                  <th style={{ width: 64 }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {materials.personnel.map((row, index) => {
                  const st = (row.cert_no || "").trim() ? certStatus(row.cert_expiry) : { label: "缺证书编号", cls: "bad" };
                  return (
                    <tr key={index}>
                      <td className="num muted">{index + 1}</td>
                      <td>
                        <input
                          value={row.name}
                          placeholder="张建国"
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
                          placeholder="一级建造师 京 1234…"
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
                        <span className={`status-chip ${st.cls}`}>{st.label}</span>
                      </td>
                      <td>
                        <button className="ghost small" onClick={() => removePerson(index)}>
                          删除
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </section>
      )}
    </div>
  );
}