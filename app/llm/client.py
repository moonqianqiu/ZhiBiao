"""LLM 客户端：全项目唯一实例化点。

网关兼容性处理：
- 优先带 response_format=json_object；不支持（400）时去掉，退回 prompt 约束 + 截取 + 重试；
- 超时 / 连接失败 / 429 按指数退避重试，最终抛 LLMUnavailable，由上层降级，不让整条流水线崩。
"""

from __future__ import annotations

import json
import re
import threading
import time
from typing import Any, Callable

from openai import (
    APIConnectionError,
    APITimeoutError,
    BadRequestError,
    InternalServerError,
    OpenAI,
    RateLimitError,
)

from app.config import Settings

FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.S)
JSON_OBJECT = re.compile(r"\{.*\}", re.S)
RETRYABLE = (APITimeoutError, APIConnectionError, RateLimitError, InternalServerError)

UsageHook = Callable[[str, str, int, int, int, "str | None"], None]


class LLMUnavailable(RuntimeError):
    pass


class LLMTruncated(LLMUnavailable):
    """输出被 max_tokens 截断：调用方应缩小输入窗口后重试。"""


class LLMClient:
    """usage 回调签名：(stage, model, prompt_tokens, completion_tokens, ms, error)。"""

    def __init__(self, cfg: Settings, on_usage: UsageHook | None = None) -> None:
        self.cfg = cfg
        self.on_usage = on_usage
        self.stage = "unknown"
        # 章节写作可能多线程并行；每个线程持有独立的 HTTP 客户端，避免共享连接状态
        self._local = threading.local()

    def _get_client(self) -> OpenAI:
        client = getattr(self._local, "client", None)
        if client is None:
            client = OpenAI(
                base_url=self.cfg.llm_base_url or None,
                api_key=self.cfg.llm_api_key or "not-set",
                timeout=self.cfg.llm_timeout_seconds,
                max_retries=0,  # 重试逻辑自己控制，便于降级
            )
            self._local.client = client
        return client

    @property
    def available(self) -> bool:
        return bool(self.cfg.llm_base_url and self.cfg.llm_api_key and self.cfg.llm_model)

    def _record(self, resp: Any, started: float, error: Exception | None = None) -> None:
        if self.on_usage is None:
            return
        usage = getattr(resp, "usage", None)
        try:
            self.on_usage(
                self.stage,
                getattr(resp, "model", None) or self.cfg.llm_model,
                int(getattr(usage, "prompt_tokens", 0) or 0),
                int(getattr(usage, "completion_tokens", 0) or 0),
                int((time.monotonic() - started) * 1000),
                f"{type(error).__name__}: {error}" if error else None,
            )
        except Exception:  # noqa: BLE001 - 计量失败不能拖垮业务调用
            pass

    def _chat(
        self, system: str, user: str, json_mode: bool, no_think: bool, max_tokens: int | None = None
    ) -> tuple[str, str]:
        kwargs: dict[str, Any] = {
            "model": self.cfg.llm_model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self.cfg.llm_temperature,
            "max_tokens": max_tokens or self.cfg.llm_max_tokens,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if no_think:
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        started = time.monotonic()
        try:
            resp = self._get_client().chat.completions.create(**kwargs)
        except Exception as exc:
            self._record(None, started, exc)
            raise
        self._record(resp, started)
        choice = resp.choices[0]
        return choice.message.content or "", choice.finish_reason or ""

    def call_json(self, system: str, user: str, max_tokens: int | None = None) -> dict[str, Any]:
        if not self.available:
            raise LLMUnavailable("LLM 未配置：请填 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")

        # 网关能力不确定：先关思考 + JSON 模式，再逐级降级
        capabilities = [(True, True), (False, True), (True, False), (False, False)]
        last_error: Exception | None = None
        cap_index = 0

        for attempt in range(self.cfg.llm_max_retries + 1):
            json_mode, no_think = capabilities[min(cap_index, len(capabilities) - 1)]
            try:
                content, finish = self._chat(system, user, json_mode, no_think, max_tokens)
                if finish == "length":
                    raise LLMTruncated("输出被 max_tokens 截断")
                return _parse_json(content)
            except BadRequestError as exc:
                last_error = exc
                cap_index += 1  # 网关不认识某个参数，换一组再试
            except RETRYABLE as exc:
                last_error = exc
                time.sleep(min(2**attempt, 8))
            except (json.JSONDecodeError, ValueError) as exc:
                last_error = exc
                user = user + "\n\n只输出一个 JSON 对象，不要解释、不要 Markdown。"
        raise LLMUnavailable(f"LLM 调用失败（{type(last_error).__name__}）：{last_error}")

    def call_text(self, system: str, user: str, max_tokens: int | None = None) -> str:
        """写正文用：纯文本输出，同样先关思考再降级。"""
        if not self.available:
            raise LLMUnavailable("LLM 未配置：请填 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL")

        no_think = True
        last_error: Exception | None = None
        for attempt in range(self.cfg.llm_max_retries + 1):
            try:
                content, finish = self._chat(system, user, False, no_think, max_tokens)
                if finish == "length":
                    raise LLMTruncated("正文输出被 max_tokens 截断")
                return content.strip()
            except BadRequestError as exc:
                last_error = exc
                no_think = False
            except RETRYABLE as exc:
                last_error = exc
                time.sleep(min(2**attempt, 8))
        raise LLMUnavailable(f"LLM 调用失败（{type(last_error).__name__}）：{last_error}")


def _parse_json(content: str) -> dict[str, Any]:
    text = FENCE.sub("", content.strip()).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        m = JSON_OBJECT.search(text)
        if not m:
            raise
        data = json.loads(m.group(0))
    if not isinstance(data, dict):
        raise ValueError("顶层不是 JSON 对象")
    return data
