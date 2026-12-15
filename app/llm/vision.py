"""视觉 / OCR 客户端：把一页图片送出去，换回文字 + 印章判断。

PaddleOCR-VL 是 OCR 模型，不是对话模型，各家网关对“图片怎么塞”的约定不完全一致。
这里按 OpenAI 兼容的 `image_url`（data URL）发，Prompts 里明确要求：先原样输出文字，
最后一行用固定格式回答有没有红色印章。解析时只认那一行，拿不到就当“没检出”，
绝不因为第三方返回格式变化而把标书判成缺章。

默认关闭：`AI_API_KEY` 为空时 `available` 为 False，页面上的 OCR 开关也不显示可用。
标书原文/页面图片属于数据出境，开之前必须由用户在页面上显式勾选。
"""

from __future__ import annotations

import base64
import re

from openai import OpenAI

from app.config import Settings, get_settings

SEAL_PROMPT = (
    "这是一页投标文件的扫描图。请完成两件事：\n"
    "1. 原样输出页面上的全部文字（保留换行，不要总结、不要改写）；\n"
    "2. 最后单独一行输出 `SEAL: 是` 或 `SEAL: 否`，表示页面右下角或落款处是否存在"
    "红色公章/印章图案（签名、手写不算印章）。"
)
SEAL_LINE = re.compile(r"SEAL\s*[:：]\s*(是|有|yes|true|否|无|no|false)", re.I)


class VisionUnavailable(RuntimeError):
    """视觉服务不可用（没配 key、超时、模型不支持图片输入）。"""


class OCRResult:
    __slots__ = ("text", "seal", "raw")

    def __init__(self, text: str, seal: bool | None, raw: str) -> None:
        self.text = text
        self.seal = seal
        self.raw = raw

    def __repr__(self) -> str:  # 便于 CLI 与日志
        return f"OCRResult(chars={len(self.text)}, seal={self.seal})"


class OCRClient:
    def __init__(self, cfg: Settings | None = None) -> None:
        self.cfg = cfg or get_settings()
        self._client: OpenAI | None = None

    @property
    def available(self) -> bool:
        return bool(self.cfg.ai_base_url and self.cfg.ai_api_key and self.cfg.ocr_model)

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(
                base_url=self.cfg.ai_base_url or None,
                api_key=self.cfg.ai_api_key or "not-set",
                timeout=self.cfg.ocr_timeout_seconds,
                max_retries=0,
            )
        return self._client

    def read_page(self, png: bytes, prompt: str = SEAL_PROMPT) -> OCRResult:
        if not self.available:
            raise VisionUnavailable("未配置 AI_API_KEY / OCR_MODEL")
        data_url = "data:image/png;base64," + base64.b64encode(png).decode()
        try:
            resp = self.client.chat.completions.create(
                model=self.cfg.ocr_model,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": data_url}},
                        ],
                    }
                ],
            )
        except Exception as exc:  # noqa: BLE001 - 统一收敛成不可用
            raise VisionUnavailable(f"{type(exc).__name__}: {exc}") from exc

        raw = (resp.choices[0].message.content or "").strip() if resp.choices else ""
        seal: bool | None = None
        match = SEAL_LINE.search(raw)
        if match:
            seal = match.group(1).lower() in ("是", "有", "yes", "true")
            raw = raw[: match.start()].rstrip()
        return OCRResult(text=raw, seal=seal, raw=resp.choices[0].message.content or "")