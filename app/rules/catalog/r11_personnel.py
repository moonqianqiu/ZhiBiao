"""R11 人员证书缺失。

有人员章节后，用人员素材库核对关键岗位、证书编号与有效期。
缺证书编号/证书过期是确定缺陷；有效期缺失或格式不对，判无法核验，不猜。
"""

from __future__ import annotations

from datetime import date

from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

KEY_ROLES = ("项目经理", "技术负责人", "安全管理人员")
# 只有这些“真在要管理人员”的表述才触发本章核对；泛泛的“人员”在售后服务方案等评分标准里
# 太常见（如“机构设置完善、人员齐备”），会把普通货物项目误判成缺“项目管理机构与人员”章。
PERSONNEL_REQ_KEYWORDS = (
    "项目经理",
    "技术负责人",
    "建造师",
    "项目负责人",
    "项目管理人员",
    "项目管理机构",
    "项目管理班子",
    "拟投入人员",
    "拟投入本项目人员",
    "拟派人员",
    "拟派项目",
    "人员配置",
    "人员配备",
)
# 标书不一定单设“项目管理机构与人员”章：人员响应也可能写进“其他评审因素应答”或团队配置表。
# 正文出现成组的岗位配置时，同样视为已有人员响应，不再误报缺章。
BODY_ROLE_HINTS = (
    "项目经理",
    "项目负责人",
    "技术负责人",
    "质量负责人",
    "安全管理人员",
    "售后服务负责人",
    "拟投入人员",
    "项目管理机构",
    "项目组织与人员配置",
    "项目管理人员",
)


def _has_personnel_body(body: str) -> bool:
    text = body or ""
    roles = {hint for hint in BODY_ROLE_HINTS if hint in text}
    return len(roles) >= 2 or "项目组织与人员配置" in text or "项目管理机构" in text


class PersonnelCertificateRule:
    id = "R11"
    title = "人员证书缺失"
    severity = "major"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        req_text = "\n".join(s.factor + " " + s.standard for s in ctx.score_items if s.kind == "score")
        req_text += "\n" + "\n".join(ctx.required_sections)
        needs_personnel = any(k in req_text for k in PERSONNEL_REQ_KEYWORDS)
        if not needs_personnel:
            return []

        chapter = next(
            (
                s
                for s in ctx.sections
                if any(
                    k in s.title
                    for k in ("项目管理机构", "人员", "项目经理", "项目负责人", "拟投入", "管理班子")
                )
            ),
            None,
        )
        if chapter is None:
            chapter = next((s for s in ctx.sections if _has_personnel_body(s.body)), None)
        if chapter is None:
            return [
                fix(
                    self.id,
                    "招标文件对项目管理人员有要求，标书没有对应章节",
                    suggestion="新增“项目管理机构与人员”章，列明项目经理、技术负责人及证书",
                )
            ]

        people = [p for p in ctx.personnel if p.name.strip() or p.cert_no.strip()]
        if not people:
            return [
                unknown(
                    self.id,
                    "有人员章节，但人员素材库为空，无法核对证书编号与有效期",
                    section_id=chapter.id,
                )
            ]

        expected = [role for role in KEY_ROLES if role in req_text]
        missing_roles = [
            role for role in expected if not any(role in (p.role or "") for p in people)
        ]
        if missing_roles:
            return [
                fix(
                    self.id,
                    f"人员素材库缺少招标文件要求的关键岗位：{'、'.join(missing_roles)}",
                    suggestion="补齐岗位人员，并在项目管理机构章中列明姓名、岗位与证书",
                    section_id=chapter.id,
                )
            ]

        no_cert = [p.name or "未命名" for p in people if not p.cert_no.strip()]
        if no_cert:
            return [
                fix(
                    self.id,
                    f"人员素材库有 {len(no_cert)} 人缺证书编号：{'、'.join(no_cert[:5])}",
                    suggestion="补录建造师/安全考核等证书编号，并与证书扫描件核对",
                    section_id=chapter.id,
                )
            ]

        today = date.today()
        expired: list[str] = []
        bad_date: list[str] = []
        for person in people:
            raw = (person.cert_expiry or "").strip().replace("/", "-")
            if not raw:
                bad_date.append(person.name or "未命名")
                continue
            try:
                expiry = date.fromisoformat(raw)
            except ValueError:
                bad_date.append(f"{person.name or '未命名'}（{raw}）")
                continue
            if expiry < today:
                expired.append(f"{person.name or '未命名'}（{expiry.isoformat()}）")

        if expired:
            return [
                fix(
                    self.id,
                    f"有 {len(expired)} 人证书已过期：{'、'.join(expired[:5])}",
                    suggestion="更换持有效证书的人员，或续期后更新证书编号与有效期",
                    section_id=chapter.id,
                )
            ]
        if bad_date:
            return [
                unknown(
                    self.id,
                    f"有 {len(bad_date)} 人证书有效期缺失或格式不对：{'、'.join(bad_date[:5])}",
                    section_id=chapter.id,
                )
            ]
        return []


rule = PersonnelCertificateRule()
