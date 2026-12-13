import { useEffect, useState } from "react";
import { api, type BidderProfile } from "../api";

const EMPTY: BidderProfile = {
  company_name: "",
  credit_code: "",
  legal_rep: "",
  address: "",
  bank_name: "",
  bank_account: "",
  phone: "",
  email: "",
  extra: {},
};

const FIELDS: Array<[keyof BidderProfile, string, string]> = [
  ["company_name", "单位名称", "与营业执照一致，会填进“投标人名称/单位名称”类占位符"],
  ["credit_code", "统一社会信用代码", "18 位信用代码"],
  ["legal_rep", "法定代表人", "姓名；签字仍需手写"],
  ["address", "地址", "注册地址或通讯地址"],
  ["bank_name", "开户银行", "用于投标函、保证金等"],
  ["bank_account", "银行账号", "账号只在能明确匹配时建议，需人工复核"],
  ["phone", "联系电话", ""],
  ["email", "电子邮箱", ""],
];

export default function Bidder() {
  const [profile, setProfile] = useState<BidderProfile>(EMPTY);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .bidder()
      .then((p) => setProfile({ ...EMPTY, ...p, extra: p.extra ?? {} }))
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, []);

  function patch(key: keyof BidderProfile, value: string) {
    setProfile((p) => ({ ...p, [key]: value }));
  }

  async function save() {
    setSaving(true);
    setError(null);
    setNote(null);
    try {
      const saved = await api.saveBidder(profile);
      setProfile({ ...EMPTY, ...saved, extra: saved.extra ?? {} });
      setNote("已保存；回到检查页的待填清单，就能用这些信息回填。");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="page narrow">
      <header className="page-head">
        <div>
          <h1>投标人资料</h1>
          <p className="muted">
            只存在本项目的 PostgreSQL 里，用于给待填清单生成建议值；不会上传到模型。
          </p>
        </div>
        <button className="primary" disabled={saving || loading} onClick={() => void save()}>
          {saving ? "保存中…" : "保存"}
        </button>
      </header>

      {error && <div className="alert bad">{error}</div>}
      {note && <div className="alert info">{note}</div>}

      <section className="panel">
        {loading ? (
          <p className="empty">加载中…</p>
        ) : (
          <div className="profile-grid">
            {FIELDS.map(([key, label, hint]) => (
              <label className="profile-field" key={key}>
                <span>{label}</span>
                <input
                  value={(profile[key] as string) ?? ""}
                  onChange={(e) => patch(key, e.target.value)}
                  placeholder={hint || label}
                />
                {hint && <small>{hint}</small>}
              </label>
            ))}
          </div>
        )}
      </section>

      <p className="muted small">
        回填只填“能明确匹配”的文字：金额、工期、证书编号和签字盖章不会自动填，需要人工确认。
      </p>
    </div>
  );
}
