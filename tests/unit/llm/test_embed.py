"""向量与视觉两个客户端：只测“没配 key 时关得干净、相似度算得对”，不打网络。"""

from __future__ import annotations

import pytest

from app.config import Settings
from app.llm.embed import Embedder, EmbedUnavailable, cosine
from app.llm.vision import OCRClient, VisionUnavailable


def _cfg(**kwargs) -> Settings:
    base = {"ai_api_key": "", "ai_base_url": "https://api.siliconflow.cn/v1"}
    return Settings(**{**base, **kwargs})


def test_cosine_basic() -> None:
    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert cosine([0, 0], [1, 0]) == 0.0, "零向量不能除零"
    assert cosine([1, 0], [1, 0, 0]) == 0.0, "维度不一致直接当不相似"


def test_embedder_disabled_without_key() -> None:
    embedder = Embedder(_cfg())
    assert embedder.available is False
    with pytest.raises(EmbedUnavailable):
        embedder.encode(["评分项"])


def test_embedder_disabled_without_model() -> None:
    assert Embedder(_cfg(ai_api_key="sk-test", embed_model="")).available is False


def test_ocr_disabled_without_key() -> None:
    ocr = OCRClient(_cfg())
    assert ocr.available is False
    with pytest.raises(VisionUnavailable):
        ocr.read_page(b"\x89PNG")