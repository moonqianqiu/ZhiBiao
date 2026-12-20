from __future__ import annotations

import threading
import time

from app.generation.writer import write_all
from app.outline.dto import OutlineSection
from app.rules.context import FactView


def _sections(count: int = 3) -> list[OutlineSection]:
    return [
        OutlineSection(id=i, seq=i, title=f"章节{i}", strategy="llm", target_words=120)
        for i in range(1, count + 1)
    ]


def _facts() -> dict[str, FactView]:
    return {"project_name": FactView(key="project_name", value="测试项目", state="ok", page=1)}


class ConcurrentFakeLLM:
    def __init__(self, workers: int) -> None:
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.barrier = threading.Barrier(workers, timeout=5)
        self.use_barrier = True
        self.fail_titles: set[str] = set()

    def call_text(self, system: str, user: str, max_tokens: int | None = None) -> str:
        title = user.split("【本章标题】", 1)[1].split("\n", 1)[0].strip()
        if title in self.fail_titles:
            raise RuntimeError("模拟单章异常")
        with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            # 让同批任务在这里对齐，证明线程池确实并发执行
            if self.use_barrier:
                self.barrier.wait()
            # 让后面的章节先完成，用来验证最终结果仍按 seq 排序
            seq = int(title.replace("章节", ""))
            time.sleep(0.03 * (4 - seq))
            return ("本项目将按招标文件要求组织实施，确保质量、进度和安全满足合同约定。" * 5)[:150]
        finally:
            with self.lock:
                self.active -= 1


def test_write_all_runs_llm_sections_in_parallel_and_keeps_order() -> None:
    llm = ConcurrentFakeLLM(workers=3)
    seen: list[int] = []
    result = write_all(
        _sections(3),
        _facts(),
        llm=llm,  # type: ignore[arg-type]
        max_workers=3,
        progress=lambda d: seen.append(d.seq),
    )
    assert llm.max_active == 3
    assert [d.seq for d in result.sections] == [1, 2, 3]
    assert sorted(seen) == [1, 2, 3]
    assert result.stats["sections"] == 3


def test_write_all_serial_when_workers_is_one() -> None:
    llm = ConcurrentFakeLLM(workers=1)
    result = write_all(_sections(2), _facts(), llm=llm, max_workers=1)  # type: ignore[arg-type]
    assert llm.max_active == 1
    assert [d.seq for d in result.sections] == [1, 2]


def test_write_all_isolates_single_chapter_failure() -> None:
    llm = ConcurrentFakeLLM(workers=2)
    llm.use_barrier = False
    llm.fail_titles.add("章节2")
    result = write_all(_sections(2), _facts(), llm=llm, max_workers=2)  # type: ignore[arg-type]
    by_seq = {d.seq: d for d in result.sections}
    assert by_seq[1].status != "degraded"
    assert by_seq[2].status == "degraded"
    assert any("章节生成异常" in w for w in by_seq[2].warnings)