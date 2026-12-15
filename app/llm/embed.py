"""向量模型：给“文字对不上但意思对得上”的场景兜一层。

目前只有一个用处——标书体检里把评分项（R03）落到章节上：字面匹配（整串 / 2 字词块）
都失败时，再看语义相似度。所以特意做成“没配 key 就整体关闭、调用失败也不抛”：
规则结论不能因为第三方服务抖动而变化。

默认走硅基流动的免费 `BAAI/bge-m3`，在 `.env` 里配 `AI_API_KEY` 即可启用。
"""

from __future__ import annotations

import math

from openai import OpenAI

from app.config import Settings, get_settings


class EmbedUnavailable(RuntimeError):
    """向量服务不可用（没配 key、超时、限流）。调用方应降级而不是报错。"""


class Embedder:
    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or get_settings()
        self._client: OpenAI | None = None

    @property
    def available(self) -> bool:
        return bool(self.cfg.ai_base_url and self.cfg.ai_api_key and self.cfg.embed_model)

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(
                base_url=self.cfg.ai_base_url or None,
                api_key=self.cfg.ai_api_key or "not-set",
                timeout=self.cfg.embed_timeout_seconds,
                max_retries=0,
            )
        return self._client

    def encode(self, texts: list[str]) -> list[list[float]]:
        """批量取向量。空串会被替换成占位符，避免服务端拒收。"""
        if not self.available:
            raise EmbedUnavailable("未配置 AI_API_KEY / EMBED_MODEL")
        if not texts:
            return []
        try:
            resp = self.client.embeddings.create(
                model=self.cfg.embed_model,
                input=[t if t.strip() else "空" for t in texts],
            )
        except Exception as exc:  # noqa: BLE001 - 统一收敛成不可用
            raise EmbedUnavailable(f"{type(exc).__name__}: {exc}") from exc
        return [list(item.embedding) for item in resp.data]


def cosine(a: list[float], b: list[float]) -> float:
    """余弦相似度；任一侧为零向量时返回 0，不抛异常。"""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)