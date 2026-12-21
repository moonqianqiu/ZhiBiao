"""五步后处理：截断 → 编号 → 占位符 → 禁用词 → 字数。

原则：能机械修的就机械修；修不了（禁用词、字数不足）就把状态标出来，
绝不静默交付一份"看起来正常"的稿子。
"""

from __future__ import annotations

import re

from app.config import Settings

_STATUS_FAILED = "failed"
_STATUS_SHORT = "short"
_STATUS_DEGRADED = "degraded"
_STATUS_OK = "ok"

_CHAPTER_NO = re.compile(r"^\s*第[一二三四五六七八九十百零〇\d]+[章节][^\n]*\n?", re.M)
_PLACEHOLDER = re.compile(r"(【待填写】|【待补充】|待填写|待补充|XXX|xxx|×××|—{2,}|_{2,}|\*{3,})")
# 服务方案里“投入车辆共【待填写】辆”这类自造资源数量占位：不编数字，也不留空，
# 改成按项目需求配置的定性表述；企业事实类占位（证书号、业绩、报价）不在此列。
_RESOURCE_COUNT_WITH_TOTAL = re.compile(
    r"共\s*【待填写[^】]*】\s*(?:辆|台|套|名|人|个|处|座|间|项)"
)
_RESOURCE_COUNT_BARE = re.compile(r"【待填写[^】]*】\s*(?:辆|台|套|名|人|个|处|座|间|项)")
# “施工人员【待填写】人”这类名词在前的写法：替换后不能再接“的”，否则会读成“施工人员满足项目需求的人”
_RESOURCE_COUNT_AFTER_NOUN = re.compile(
    r"(?<=[人员车辆设备机组])【待填写[^】]*】\s*(?:名|人|辆|台|套|个|处|座|间|项)"
)
_SENTENCE_END = "。！？\n"


def _truncate(body: str, limit: int) -> tuple[str, bool]:
    if len(body) <= limit:
        return body, False
    window = body[:limit]
    cut = max(window.rfind(ch) for ch in _SENTENCE_END)
    if cut < limit // 2:
        return body[:limit].rstrip(), True
    return body[: cut + 1].rstrip(), True


def _normalize_numbering(body: str) -> tuple[str, bool]:
    """删掉"第X章/第X节"这类全局序号——章号由 docx 样式生成，正文里不许自带。"""
    new = _CHAPTER_NO.sub("", body)
    return new, new != body


def _normalize_placeholders(body: str) -> tuple[str, int]:
    return _PLACEHOLDER.subn("【待填写】", body)


def rewrite_resource_placeholders(body: str) -> tuple[str, int]:
    """把“共【待填写】辆 / 【待填写】名人员”等资源数量占位改写为不承诺具体数量的表述。"""
    out, n1 = _RESOURCE_COUNT_WITH_TOTAL.subn("按项目需求配置", body)
    out, n0 = _RESOURCE_COUNT_AFTER_NOUN.subn("按项目需求配置", out)
    out, n2 = _RESOURCE_COUNT_BARE.subn("满足项目需求的", out)
    return out, n0 + n1 + n2


def postprocess(
    body: str,
    target_words: int,
    cfg: Settings,
    *,
    check_length: bool = True,
    check_banned: bool = True,
) -> tuple[str, list[str], str]:
    warnings: list[str] = []
    status = _STATUS_OK

    if check_length:
        limit = max(int(target_words * cfg.gen_max_chars_ratio), 1)
        # 模型稍微超出目标（1.8x~2.5x）时保留全文，别为了凑上限把应急预案的后半段截掉
        soft_limit = max(int(target_words * 2.5), limit)
        if len(body) > soft_limit:
            body, truncated = _truncate(body, limit)
            if truncated:
                warnings.append(f"超长截断：目标 {target_words} 字，保留前 {limit} 字内完整句")

    body, renumbered = _normalize_numbering(body)
    if renumbered:
        warnings.append("已删除正文自带的第X章/节编号")

    body, replaced = _normalize_placeholders(body)
    if replaced:
        warnings.append(f"{replaced} 处占位符已统一为【待填写】")

    body, resource_fixed = rewrite_resource_placeholders(body)
    if resource_fixed:
        warnings.append(f"{resource_fixed} 处资源数量占位已改为按项目需求配置的表述")

    if check_banned:
        hits = [w for w in (*cfg.gen_banned_words, *cfg.self_damage_patterns) if w in body]
        if hits:
            status = _STATUS_FAILED
            warnings.append("命中禁用词：" + "、".join(sorted(set(hits))))

    if check_length and status == _STATUS_OK and len(body) < target_words * cfg.min_body_ratio:
        status = _STATUS_SHORT
        warnings.append(f"字数不足：{len(body)} 字，目标 {target_words} 字")

    return body, warnings, status
