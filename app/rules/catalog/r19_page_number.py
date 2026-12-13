"""R19 页码缺失或错乱。

页码在导出 docx 时由页脚域写入，正文文本层没有证据。导出后若做过页码核对，
上下文里会有 export_check（对成品渲染 PDF 后扫页脚得到的序列），规则据此判定；
没导出过就如实判无法核验，不冒充通过，也不拿“没核对”当缺陷。
"""

from __future__ import annotations

from app.rules.base import RuleResult, fix, unknown
from app.rules.context import CheckContext

MAX_LISTED = 5


class PageNumberRule:
    id = "R19"
    title = "页码缺失或错乱"
    severity = "minor"

    def evaluate(self, ctx: CheckContext) -> list[RuleResult]:
        check = ctx.export_check
        if check and check.get("stale"):
            why = check.get("stale_reason") or "正文在导出后发生了变更"
            return [
                unknown(
                    self.id,
                    f"{why}：上次的页码核对不再代表这份稿子；重新导出并勾选「核对页码」"
                    f"（上次核对 {check.get('previous_at') or '未知日期'}）",
                )
            ]
        if not check or not check.get("at"):
            return [unknown(self.id, "尚未做过导出核对：页码在导出阶段写入，文本层无法核对")]

        if not check.get("numbered"):
            return [
                fix(
                    self.id,
                    "成品里一页页码都没找到，页脚可能没有插入页码域",
                    severity=self.severity,
                    suggestion="确认页脚使用 PAGE 域；封面不编号，正文从第 1 页起",
                )
            ]
        if check.get("ok"):
            return []

        reasons: list[str] = []
        jumps = check.get("jumps") or []
        if jumps:
            reasons.append("页码不连续：" + "；".join(jumps[:MAX_LISTED]))
        missing = [p for p in (check.get("missing_pages") or []) if p != 1]
        if missing:
            shown = "、".join(str(p) for p in missing[:MAX_LISTED])
            more = f" 等 {len(missing)} 页" if len(missing) > MAX_LISTED else ""
            reasons.append(f"第 {shown} 页没有页码{more}")

        return [
            fix(
                self.id,
                "；".join(reasons) or "页码与正文页序不一致",
                severity=self.severity,
                suggestion="重新导出并核对页码：封面不编号，正文自第 1 页起连续递增",
            )
        ]


rule = PageNumberRule()
