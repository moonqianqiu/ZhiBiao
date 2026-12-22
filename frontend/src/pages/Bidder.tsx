import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { api, type BidderProfile, type BidderProfileSummary, type Materials, type PerformanceItem, type PersonItem } from "../api";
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
  company_name_en: "",
  business_term: "",
  registration_authority: "",
  company_website: "",
  fax: "",
  bidder_role: "",
  legal_rep_id_no: "",
  legal_rep_phone: "",
  office_postal_code: "",
  qualification_authority: "",
  qualification_issue_date: "",
  iso_cert_no: "",
  iso_cert_expiry: "",
  credit_rating: "",
  tax_credit_level: "",
  social_insurance_count: "",
  no_major_violation: "",
  bank_address: "",
  basic_account_license_no: "",
  authorized_rep_title: "",
  authorized_rep_phone: "",
  authorization_valid_until: "",
  contact_department: "",
  contact_title: "",
  audit_report_note: "",
  debt_ratio: "",
  bank_credit_line: "",
  credit_proof_note: "",
  product_brand: "",
  product_model: "",
  product_origin: "",
  executive_standard: "",
  production_license_no: "",
  inspection_report_no: "",
  warranty_period: "",
  supply_cycle: "",
  capacity_note: "",
  local_service_address: "",
  local_service_phone: "",
  after_sales_count: "",
  stamps: [],
  extra: {},
};

const EMPTY_PERF: PerformanceItem = {
  name: "",
  amount: "",
  completed_at: "",
  proof: "",
  purchaser: "",
  contract_no: "",
  signed_at: "",
  acceptance_at: "",
  subject: "",
  is_similar: "",
  contact: "",
};
const EMPTY_PERSON: PersonItem = {
  name: "",
  role: "",
  cert_no: "",
  cert_expiry: "",
  cert_name: "",
  major: "",
  title: "",
  education: "",
  work_years: "",
  social_security_months: "",
  phone: "",
};

interface ProductSpecRow {
  product: string;
  model: string;
  param: string;
  value: string;
  unit: string;
}

const EMPTY_PRODUCT_SPEC: ProductSpecRow = {
  product: "",
  model: "",
  param: "",
  value: "",
  unit: "",
};

function productSpecsOf(extra: Record<string, unknown> | undefined): ProductSpecRow[] {
  const raw = extra?.product_specs;
  if (!Array.isArray(raw)) return [];
  return raw
    .filter((item): item is Record<string, unknown> => !!item && typeof item === "object")
    .map((item) => ({
      product: String(item.product ?? ""),
      model: String(item.model ?? ""),
      param: String(item.param ?? ""),
      value: String(item.value ?? ""),
      unit: String(item.unit ?? ""),
    }));
}

const STAMP_KINDS: Array<{ kind: string; label: string; hint: string }> = [
  { kind: "company_seal", label: "企业公章", hint: "用于“投标人（盖章）”落款" },
  { kind: "legal_rep_seal", label: "法定代表人章", hint: "用于“法定代表人（签章）”落款" },
  { kind: "authorized_sign", label: "授权代表签字", hint: "用于“授权代表（签字）”落款" },
];

type FieldKey = Exclude<keyof BidderProfile, "extra" | "updated_at" | "stamps">;
type Tab = "profile" | "performances" | "personnel" | "products" | "stamps" | "knowledge";

interface FieldDef {
  key: FieldKey;
  label: string;
  hint: string;
  span?: 1 | 2 | 3;
  textarea?: boolean;
  list?: string[];
  optional?: boolean;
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
      { key: "postal_code", label: "注册地址邮编", hint: "6 位邮编" },
      { key: "office_address", label: "办公 / 通讯地址", hint: "实际办公或通讯地址", span: 2 },
      { key: "office_postal_code", label: "办公地址邮编", hint: "6 位邮编", optional: true },
      { key: "business_scope", label: "经营范围", hint: "按营业执照摘录核心经营范围", span: 3, textarea: true },
      { key: "company_name_en", label: "英文名称", hint: "英文全称", span: 2, optional: true },
      { key: "business_term", label: "营业期限", hint: "如：2020-01-01 至 长期", optional: true },
      { key: "registration_authority", label: "登记机关", hint: "营业执照登记机关", optional: true },
      { key: "company_website", label: "公司官网", hint: "https://…", optional: true },
      { key: "fax", label: "传真", hint: "含区号", optional: true },
      { key: "bidder_role", label: "投标人角色", hint: "制造商 / 代理商 / 经销商 / 服务商", list: ["制造商", "代理商", "经销商", "服务商", "其他"], optional: true },
    ],
  },
  {
    title: "资质与体系认证",
    desc: "企业资质、体系认证与信用记录",
    fields: [
      { key: "qualification", label: "资质类别及等级", hint: "如：环保工程专业承包三级", span: 2 },
      { key: "qualification_no", label: "资质证书编号", hint: "资质证书上的编号" },
      { key: "qualification_expiry", label: "资质有效期", hint: "YYYY-MM-DD 或 长期有效" },
      { key: "qualification_authority", label: "资质发证机关", hint: "发证单位名称", optional: true },
      { key: "qualification_issue_date", label: "资质发证日期", hint: "YYYY-MM-DD", optional: true },
      { key: "safety_cert_no", label: "安全生产许可证编号", hint: "（京）JZ 安许证字…", span: 2, optional: true },
      { key: "safety_cert_expiry", label: "安全生产许可证有效期", hint: "YYYY-MM-DD", optional: true },
      { key: "iso_cert", label: "体系认证", hint: "如：ISO 9001 / ISO 14001 / ISO 45001", span: 2, optional: true },
      { key: "iso_cert_no", label: "体系认证证书编号", hint: "认证证书编号", optional: true },
      { key: "iso_cert_expiry", label: "体系认证有效期", hint: "YYYY-MM-DD", optional: true },
      { key: "credit_rating", label: "信用等级", hint: "如：AAA", optional: true },
      { key: "tax_credit_level", label: "纳税信用等级", hint: "如：A 级", optional: true },
      { key: "social_insurance_count", label: "社保参保人数", hint: "如：36 人", optional: true },
      { key: "no_major_violation", label: "无重大违法记录", hint: "填「是」或「否」", list: ["是", "否"], optional: true },
    ],
  },
  {
    title: "账户、授权与联系人",
    desc: "开户、授权委托与联系人信息",
    fields: [
      { key: "bank_name", label: "开户银行", hint: "如：中国工商银行北京示例支行", span: 2 },
      { key: "bank_account", label: "银行账号", hint: "对公账号" },
      { key: "bank_branch_no", label: "开户行联行号", hint: "12 位联行号", optional: true },
      { key: "bank_address", label: "开户行地址", hint: "开户行所在地址", span: 2, optional: true },
      { key: "basic_account_license_no", label: "基本户开户许可证编号", hint: "开户许可证 / 基本存款账户编号", optional: true },
      { key: "legal_rep", label: "法定代表人", hint: "与营业执照一致；签字仍需手写" },
      { key: "legal_rep_id_no", label: "法定代表人身份证号", hint: "18 位身份证号", optional: true },
      { key: "legal_rep_phone", label: "法定代表人电话", hint: "座机或手机", optional: true },
      { key: "authorized_rep", label: "授权代表 / 委托代理人", hint: "授权委托书中的受托人姓名" },
      { key: "authorized_rep_title", label: "授权代表职务", hint: "如：商务经理", optional: true },
      { key: "authorized_rep_phone", label: "授权代表电话", hint: "座机或手机", optional: true },
      { key: "authorization_valid_until", label: "授权委托书有效期", hint: "YYYY-MM-DD 或 长期", optional: true },
      { key: "contact_person", label: "联系人", hint: "项目或投标联系人" },
      { key: "contact_department", label: "联系人部门", hint: "如：市场部 / 投标部", optional: true },
      { key: "contact_title", label: "联系人职务", hint: "如：商务主管", optional: true },
      { key: "phone", label: "联系电话", hint: "座机或手机" },
      { key: "email", label: "电子邮箱", hint: "用于澄清与通知" },
    ],
  },
  {
    title: "财务与声明",
    desc: "财务数据、信用与中小企业声明",
    fields: [
      { key: "small_enterprise_type", label: "中小企业类型", hint: "用于中小企业声明函", list: ["大型企业", "中型企业", "小型企业", "微型企业", "非中小企业"] },
      { key: "employees", label: "从业人员", hint: "上一年度从业人员数量" },
      { key: "annual_revenue", label: "上一年度营业收入", hint: "如：2800 万元" },
      { key: "total_assets", label: "资产总额", hint: "如：1950 万元" },
      { key: "industry", label: "所属行业", hint: "如：商务服务业" },
      { key: "debt_ratio", label: "资产负债率", hint: "如：35%", optional: true },
      { key: "bank_credit_line", label: "银行授信额度", hint: "如：500 万元", optional: true },
      { key: "audit_report_note", label: "审计报告情况", hint: "如：近三年审计报告齐全", span: 2, optional: true },
      { key: "credit_proof_note", label: "资信证明情况", hint: "如：开户行出具的有效资信证明", span: 2, optional: true },
      { key: "disabled_welfare_unit", label: "残疾人福利性单位", hint: "填「是」或「否」，用于声明函自动勾选", list: ["否", "是"], optional: true },
    ],
  },
  {
    title: "产品与售后",
    desc: "主要产品、生产许可与售后服务能力",
    fields: [
      { key: "product_name", label: "主要产品 / 服务", hint: "如：职工会员普惠服务", span: 2 },
      { key: "manufacturer", label: "生产厂名称", hint: "货物制造商名称", span: 2 },
      { key: "factory_address", label: "生产厂址", hint: "生产厂注册地址", span: 2, optional: true },
      { key: "product_brand", label: "产品品牌", hint: "如：自有品牌名称", optional: true },
      { key: "product_model", label: "规格型号", hint: "主要规格或型号", optional: true },
      { key: "product_origin", label: "产地", hint: "如：北京市", optional: true },
      { key: "executive_standard", label: "执行标准", hint: "国家标准 / 行业标准编号", optional: true },
      { key: "production_license_no", label: "生产许可证编号", hint: "如适用", optional: true },
      { key: "inspection_report_no", label: "检测报告编号", hint: "第三方检测报告编号", optional: true },
      { key: "warranty_period", label: "质保期", hint: "如：2 年", optional: true },
      { key: "supply_cycle", label: "供货周期", hint: "如：合同签订后 15 日内", optional: true },
      { key: "capacity_note", label: "产能 / 库存说明", hint: "如：月产能 5000 件", span: 2, optional: true },
      { key: "local_service_address", label: "本地服务网点地址", hint: "项目所在地服务网点", span: 2, optional: true },
      { key: "local_service_phone", label: "本地服务网点电话", hint: "服务热线", optional: true },
      { key: "after_sales_count", label: "售后人员数量", hint: "如：8 人", optional: true },
      { key: "product_cost_ratio", label: "产品成本占比", hint: "如：100%" },
      { key: "component_cost_ratio", label: "境内组件成本占比", hint: "如：85%", optional: true },
      { key: "key_component", label: "关键组件", hint: "如：普惠服务管理系统", optional: true },
      { key: "key_process", label: "关键工序", hint: "如：活动策划、现场执行", optional: true },
    ],
  },
];

const ALL_FIELDS = FIELD_GROUPS.flatMap((g) => g.fields);
const CORE_FIELDS = ALL_FIELDS.filter((f) => !f.optional);
const OPTIONAL_FIELDS = ALL_FIELDS.filter((f) => f.optional);

const TABS: Array<{ key: Tab; label: string; desc: string; icon: ReactNode }> = [
  { key: "profile", label: "基本信息", desc: "企业概况与资质证照", icon: <IconLayers width={16} height={16} /> },
  { key: "performances", label: "业绩", desc: "业绩核对底稿", icon: <IconFolder width={16} height={16} /> },
  { key: "personnel", label: "人员", desc: "人员证书底稿", icon: <IconUsers width={16} height={16} /> },
  { key: "products", label: "产品参数", desc: "拟投产品实测参数", icon: <IconSpark width={16} height={16} /> },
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
  const [profiles, setProfiles] = useState<BidderProfileSummary[]>([]);
  const [activeId, setActiveId] = useState<number | null>(null);
  const [profileBusy, setProfileBusy] = useState(false);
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
    tabParam === "performances" ||
    tabParam === "personnel" ||
    tabParam === "products" ||
    tabParam === "stamps" ||
    tabParam === "knowledge"
      ? tabParam
      : "profile";

  const activeProfile = profiles.find((p) => p.id === activeId) ?? null;
  const canEdit = activeProfile ? activeProfile.can_edit : false;
  const activeIsDefault = activeProfile ? activeProfile.is_default === true || activeProfile.id === 1 : false;

  async function refreshProfiles(preferId?: number | null): Promise<BidderProfileSummary[]> {
    const list = await api.bidderProfiles();
    setProfiles(list);
    setActiveId((prev) => {
      const target = preferId !== undefined ? preferId : prev;
      if (target !== null && target !== undefined && list.some((p) => p.id === target)) return target;
      return list[0]?.id ?? null;
    });
    if (list.length === 0) {
      setProfile(EMPTY_PROFILE);
      setMaterials({ performances: [], personnel: [] });
      setLoading(false);
    }
    return list;
  }

  async function loadProfile(id: number) {
    setLoading(true);
    setError(null);
    setProfileDirty(false);
    setMaterialsDirty(false);
    try {
      const [p, m] = await Promise.all([api.bidder(id), api.materials(id)]);
      setProfile({ ...EMPTY_PROFILE, ...p, stamps: p.stamps ?? [], extra: p.extra ?? {} });
      setMaterials({ performances: m.performances ?? [], personnel: m.personnel ?? [] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    let alive = true;
    api.knowledgeDocs()
      .then((list) => alive && setKnowledgeCount(list.length))
      .catch(() => undefined);
    api
      .bidderProfiles()
      .then((list) => {
        if (!alive) return;
        setProfiles(list);
        setActiveId(list[0]?.id ?? null);
        if (list.length === 0) setLoading(false);
      })
      .catch((e) => {
        if (alive) {
          setError((e as Error).message);
          setLoading(false);
        }
      });
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    if (activeId === null) return;
    void loadProfile(activeId);
  }, [activeId]);

  async function createProfile() {
    const name = window.prompt("新投标人资料名称（例如：XX 项目专用 / 经销商主体）", "新投标人资料");
    if (!name || !name.trim()) return;
    setProfileBusy(true);
    setError(null);
    setNote(null);
    try {
      const created = await api.createBidderProfile({ name: name.trim() });
      await refreshProfiles(created.id ?? null);
      setNote("已新建一份空白投标人资料，可开始填写。");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setProfileBusy(false);
    }
  }

  async function copyCurrent() {
    if (activeId === null) return;
    setProfileBusy(true);
    setError(null);
    setNote(null);
    try {
      const copied = await api.copyBidderProfile(activeId);
      await refreshProfiles(copied.id ?? null);
      setNote("已复制为你的独立资料，副本可自由修改，不影响原资料。");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setProfileBusy(false);
    }
  }

  async function renameCurrent() {
    if (activeId === null || !activeProfile) return;
    const name = window.prompt("修改资料名称", activeProfile.name);
    if (!name || !name.trim() || name.trim() === activeProfile.name) return;
    setProfileBusy(true);
    setError(null);
    setNote(null);
    try {
      await api.renameBidderProfile(activeId, name.trim());
      await refreshProfiles(activeId);
      setProfile((p) => ({ ...p, name: name.trim() }));
      setNote("资料名称已更新。");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setProfileBusy(false);
    }
  }

  async function deleteCurrent() {
    if (activeId === null || !activeProfile) return;
    if (!window.confirm(`删除资料「${activeProfile.name}」？\n只删除这份资料及其印章图片，不影响其他资料。`)) return;
    setProfileBusy(true);
    setError(null);
    setNote(null);
    try {
      await api.deleteBidderProfile(activeId);
      setNote("资料已删除。");
      await refreshProfiles(null);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setProfileBusy(false);
    }
  }

  const completeness = useMemo(() => {
    const isFilled = (f: FieldDef) => String(profile[f.key] ?? "").trim().length > 0;
    const coreFilled = CORE_FIELDS.filter(isFilled).length;
    const optionalFilled = OPTIONAL_FIELDS.filter(isFilled).length;
    return {
      filled: coreFilled,
      total: CORE_FIELDS.length,
      optionalFilled,
      optionalTotal: OPTIONAL_FIELDS.length,
      percent: CORE_FIELDS.length ? Math.round((coreFilled / CORE_FIELDS.length) * 100) : 0,
    };
  }, [profile]);

  const validPerformances = materials.performances.filter((p) => p.name.trim() && p.proof.trim()).length;
  const keyRoleCount = KEY_ROLES.filter((role) =>
    materials.personnel.some((p) => (p.role || "").includes(role) && (p.cert_no || "").trim()),
  ).length;
  const productSpecs = useMemo(() => productSpecsOf(profile.extra), [profile.extra]);
  const validProductSpecs = productSpecs.filter(
    (row) => row.product.trim() && row.param.trim() && row.value.trim(),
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

  function patchProductSpec(index: number, key: keyof ProductSpecRow, value: string) {
    const next = productSpecs.map((row, i) => (i === index ? { ...row, [key]: value } : row));
    setProfile((p) => ({ ...p, extra: { ...(p.extra || {}), product_specs: next } }));
    setProfileDirty(true);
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
      const stamps = await api.uploadStamp(kind, file, "", undefined, activeId ?? undefined);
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
      const stamps = await api.deleteStamp(id, activeId ?? undefined);
      setProfile((p) => ({ ...p, stamps }));
      setNote("盖章模板已移除。");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(null);
    }
  }

  async function save() {
    if (!canEdit) {
      setError("这是他人的投标人资料，只能查看；如需修改请先点「复制为我的资料」。");
      return;
    }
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
        const saved = await api.saveBidder({ ...profile, extra: profile.extra ?? {} }, activeId ?? undefined);
        setProfile({ ...EMPTY_PROFILE, ...saved, stamps: saved.stamps ?? [], extra: saved.extra ?? profile.extra ?? {} });
        setProfileDirty(false);
        profileSaved = true;
        notes.push("基本信息与产品参数已保存");
      }
      if (materialsDirty) {
        const saved = await api.saveMaterials(materials, activeId ?? undefined);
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
        {activeProfile ? (
          canEdit ? (
            <div className="bidder-save-box">
              <span className={`dirty-chip${dirty ? " on" : ""}`}>{dirty ? "有未保存修改" : "已同步"}</span>
              <button className="primary" disabled={saving || loading} onClick={() => void save()}>
                {saving ? "保存中…" : materialsDirty ? "保存并重算" : "保存修改"}
              </button>
            </div>
          ) : (
            <span className="readonly-chip">只读资料 · 仅可查看与复制</span>
          )
        ) : (
          <span className="muted small">尚无资料</span>
        )}
      </header>

      <section className="panel profile-library">
        <div className="profile-library-head">
          <div>
            <h2>资料列表</h2>
            <p className="muted small">可保留多份资料，按项目或主体分别维护；每份资料独立归属创建者。</p>
          </div>
          <button className="ghost small" disabled={profileBusy} onClick={() => void createProfile()}>
            ＋ 新建资料
          </button>
        </div>
        {profiles.length === 0 ? (
          <p className="empty">还没有投标人资料，点击右上角「新建资料」开始填写。</p>
        ) : (
          <div className="profile-list" role="tablist" aria-label="投标人资料列表">
            {profiles.map((p) => (
              <button
                key={p.id}
                type="button"
                role="tab"
                aria-selected={p.id === activeId}
                className={`profile-item${p.id === activeId ? " active" : ""}${p.can_edit ? "" : " readonly"}`}
                onClick={() => {
                  if (p.id === activeId) return;
                  if ((profileDirty || materialsDirty) && !window.confirm("当前资料有未保存修改，切换会丢失这些修改，继续？")) return;
                  setActiveId(p.id);
                }}
              >
                <span className="profile-item-top">
                  <strong>{p.name}</strong>
                  {p.is_default && <span className="mini-tag default">默认</span>}
                  <span className={`mini-tag${p.can_edit ? " mine" : ""}`}>
                    {p.can_edit ? (p.owner_name ? `我的 · ${p.owner_name}` : "我的") : p.owner_name || "他人"}
                  </span>
                </span>
                <small>{p.company_name || "未填公司名称"}</small>
                <small className="muted">已绑定 {p.bound_projects} 个项目</small>
              </button>
            ))}
          </div>
        )}
        {activeProfile && (
          <div className="profile-active-actions">
            <div className="profile-meta muted small">
              当前资料：<strong>{activeProfile.name}</strong>
              {activeProfile.owner_name ? ` · 归属 ${activeProfile.owner_name}` : ""}
              {activeProfile.bound_projects > 0 ? ` · 已绑定 ${activeProfile.bound_projects} 个项目` : " · 尚未绑定项目"}
            </div>
            <div className="profile-action-buttons">
              <button type="button" className="ghost small" disabled={profileBusy} onClick={() => void copyCurrent()}>
                {canEdit ? "复制一份" : "复制为我的资料"}
              </button>
              {canEdit && !activeIsDefault && (
                <>
                  <button type="button" className="ghost small" disabled={profileBusy} onClick={() => void renameCurrent()}>
                    重命名
                  </button>
                  <button type="button" className="ghost small danger" disabled={profileBusy} onClick={() => void deleteCurrent()}>
                    删除
                  </button>
                </>
              )}
            </div>
          </div>
        )}
        <p className="profile-tip muted small">
          默认投标人资料为系统内置模板，固定排第一，不能改名或删除，只可修改内容；其他资料所有编辑者可查看并复制，只有创建者本人或管理员能修改/删除，上传项目时编辑者只能绑定自己名下的资料。
        </p>
      </section>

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
            <span className="ov-label">核心资料完整度</span>
            <strong>
              {completeness.filled} <small>/ {completeness.total} 项</small>
            </strong>
            <small className="muted">
              可选补充已填 {completeness.optionalFilled}/{completeness.optionalTotal} 项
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
                      : t.key === "products"
                        ? `${validProductSpecs} 项`
                        : t.key === "stamps"
                          ? `${profile.stamps?.length ?? 0} 张`
                          : `${knowledgeCount ?? "—"} 份`}
              </small>
            </span>
          </button>
        ))}
      </div>

      {tab === "knowledge" ? (
        <KnowledgeTab onCountChange={setKnowledgeCount} />
      ) : (
        <fieldset className="bidder-fieldset" disabled={!canEdit || loading}>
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
                    <span>
                      {f.label}
                      {f.optional && <em className="field-optional">可选</em>}
                    </span>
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
            <div className="table-scroll">
            <table className="table material-table">
              <thead>
                <tr>
                  <th style={{ width: 44 }}>#</th>
                  <th style={{ minWidth: 180 }}>项目名称</th>
                  <th style={{ width: 120 }}>合同金额</th>
                  <th style={{ width: 110 }}>完成日期</th>
                  <th style={{ minWidth: 150 }}>证明材料</th>
                  <th style={{ minWidth: 150 }}>采购人名称</th>
                  <th style={{ width: 110 }}>合同编号</th>
                  <th style={{ width: 110 }}>签订日期</th>
                  <th style={{ width: 110 }}>验收日期</th>
                  <th style={{ minWidth: 150 }}>标的 / 服务内容</th>
                  <th style={{ width: 90 }}>是否类似业绩</th>
                  <th style={{ minWidth: 130 }}>联系人及电话</th>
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
                        <input
                          value={row.purchaser ?? ""}
                          placeholder="采购人 / 招标人"
                          onChange={(e) => patchPerf(index, "purchaser", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.contract_no ?? ""}
                          placeholder="合同编号"
                          onChange={(e) => patchPerf(index, "contract_no", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.signed_at ?? ""}
                          placeholder="YYYY-MM-DD"
                          onChange={(e) => patchPerf(index, "signed_at", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.acceptance_at ?? ""}
                          placeholder="YYYY-MM-DD"
                          onChange={(e) => patchPerf(index, "acceptance_at", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.subject ?? ""}
                          placeholder="合同标的 / 服务内容"
                          onChange={(e) => patchPerf(index, "subject", e.target.value)}
                        />
                      </td>
                      <td>
                        <select
                          value={row.is_similar ?? ""}
                          onChange={(e) => patchPerf(index, "is_similar", e.target.value)}
                        >
                          <option value="">未判断</option>
                          <option value="是">是</option>
                          <option value="否">否</option>
                        </select>
                      </td>
                      <td>
                        <input
                          value={row.contact ?? ""}
                          placeholder="姓名 / 电话"
                          onChange={(e) => patchPerf(index, "contact", e.target.value)}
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
            </div>
          )}
        </section>
      ) : tab === "products" ? (
        <section className="panel">
          <header className="panel-head">
            <div>
              <h2>
                <IconSpark width={18} height={18} /> 产品技术参数
              </h2>
              <p className="muted small">
                记录拟投产品的实测参数（产品名、型号、参数项、参数值、单位）；项目里选用产品后可自动回填技术参数对照表，保存后到项目检查页点「按所选产品匹配回填」生效。
              </p>
            </div>
            <button
              className="ghost"
              onClick={() => {
                const next = [...productSpecs, { ...EMPTY_PRODUCT_SPEC }];
                setProfile((p) => ({ ...p, extra: { ...(p.extra || {}), product_specs: next } }));
                setProfileDirty(true);
              }}
            >
              添加参数行
            </button>
          </header>
          {productSpecs.length === 0 ? (
            <p className="empty">还没有产品参数，点右上角「添加参数行」录入；填写需保留真实可核验的实测值。</p>
          ) : (
            <div className="table-scroll">
              <table className="table material-table product-specs-table">
                <thead>
                  <tr>
                    <th style={{ width: 44 }}>#</th>
                    <th style={{ minWidth: 170 }}>产品名称</th>
                    <th style={{ width: 130 }}>型号</th>
                    <th style={{ minWidth: 150 }}>参数项</th>
                    <th style={{ width: 130 }}>参数值</th>
                    <th style={{ width: 100 }}>单位</th>
                    <th style={{ width: 64 }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {productSpecs.map((row, index) => (
                    <tr key={index}>
                      <td className="num muted">{index + 1}</td>
                      <td>
                        <input
                          value={row.product}
                          placeholder="如：双面复膜编织布"
                          onChange={(e) => patchProductSpec(index, "product", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.model}
                          placeholder="如：BM-500"
                          onChange={(e) => patchProductSpec(index, "model", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.param}
                          placeholder="如：单位质量"
                          onChange={(e) => patchProductSpec(index, "param", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.value}
                          placeholder="如：130"
                          onChange={(e) => patchProductSpec(index, "value", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.unit}
                          placeholder="如：g/m²"
                          onChange={(e) => patchProductSpec(index, "unit", e.target.value)}
                        />
                      </td>
                      <td>
                        <button
                          className="ghost small"
                          onClick={() => {
                            const next = productSpecs.filter((_, i) => i !== index);
                            setProfile((p) => ({
                              ...p,
                              extra: { ...(p.extra || {}), product_specs: next },
                            }));
                            setProfileDirty(true);
                          }}
                        >
                          删除
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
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
                      <img src={api.stampImageUrl(stamp, activeId ?? undefined)} alt={stamp.name || item.label} />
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
            <div className="table-scroll">
            <table className="table material-table">
              <thead>
                <tr>
                  <th style={{ width: 44 }}>#</th>
                  <th style={{ width: 100 }}>姓名</th>
                  <th style={{ width: 150 }}>岗位</th>
                  <th style={{ minWidth: 150 }}>证书编号</th>
                  <th style={{ width: 120 }}>有效期</th>
                  <th style={{ width: 130 }}>证书名称</th>
                  <th style={{ width: 100 }}>专业</th>
                  <th style={{ width: 90 }}>职称</th>
                  <th style={{ width: 80 }}>学历</th>
                  <th style={{ width: 90 }}>工作年限</th>
                  <th style={{ width: 100 }}>社保缴纳月数</th>
                  <th style={{ width: 120 }}>联系电话</th>
                  <th style={{ width: 110 }}>证书状态</th>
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
                          placeholder="证书编号"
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
                        <input
                          value={row.cert_name ?? ""}
                          placeholder="如：一级建造师"
                          onChange={(e) => patchPerson(index, "cert_name", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.major ?? ""}
                          placeholder="专业"
                          onChange={(e) => patchPerson(index, "major", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.title ?? ""}
                          placeholder="职称"
                          onChange={(e) => patchPerson(index, "title", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.education ?? ""}
                          placeholder="本科 / 大专"
                          onChange={(e) => patchPerson(index, "education", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.work_years ?? ""}
                          placeholder="如：8 年"
                          onChange={(e) => patchPerson(index, "work_years", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.social_security_months ?? ""}
                          placeholder="如：36"
                          onChange={(e) => patchPerson(index, "social_security_months", e.target.value)}
                        />
                      </td>
                      <td>
                        <input
                          value={row.phone ?? ""}
                          placeholder="联系电话"
                          onChange={(e) => patchPerson(index, "phone", e.target.value)}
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
            </div>
          )}
        </section>
          )}
        </fieldset>
      )}
    </div>
  );
}