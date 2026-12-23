"""全局配置：所有阈值、路径、模型参数集中在此，代码里不出现裸数字。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "local"

    # 多用户本地会话
    session_cookie_name: str = "zb_session"
    session_ttl_hours: int = 168
    cookie_secure: bool = False

    # 数据库
    database_url: str = "postgresql+psycopg://zhibiao@localhost:5433/zhibiao"

    # LLM（OpenAI 兼容网关）
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: int = 120
    llm_max_retries: int = 2
    llm_temperature: float = 0.0
    llm_max_tokens: int = 1600

    # 第三方能力（OpenAI 兼容；默认硅基流动的免费模型，不填 key 就整块关闭）
    ai_base_url: str = "https://api.siliconflow.cn/v1"
    ai_api_key: str = ""
    # 语义匹配要把握标书的章节正文发出去，属于数据出境。
    # 这里是部署级总开关：false 则任何情况下都不发（页面上连勾选项都不显示）。
    # 即便为 true，每次体检仍需要用户在页面上显式勾选，不勾就只按字面匹配。
    ai_allow_text_egress: bool = True
    # 语义匹配：评分项 ↔ 章节（R03）。字面匹配不上时才算，阈值保守，宁可少报
    embed_model: str = "BAAI/bge-m3"
    embed_threshold: float = 0.66
    embed_timeout_seconds: int = 30
    # 扫描件 OCR：只做“无文本层页 → 文字”的兜底（PaddleOCR-VL-1.5 官方免费）。
    # 只送扫描页、默认不发；每次必须由用户在页面手动确认（数据出境）。
    ocr_model: str = "PaddlePaddle/PaddleOCR-VL-1.5"
    ocr_max_pages: int = 40  # 单次最多识别多少页，超出部分提示下一轮继续
    ocr_page_min_chars: int = 20  # 一页文本层少于这么多字，视为扫描页
    ocr_render_dpi: int = 160
    # 实测 PaddleOCR-VL-1.5 每页 75~90 秒，60 秒会大面积超时；并发 4 路时 3 页耗时 ≈ 1 页
    ocr_timeout_seconds: int = 180
    ocr_concurrency: int = 4

    # 本地路径
    data_dir: Path = PROJECT_ROOT / "data"
    upload_dir: Path = PROJECT_ROOT / "data" / "uploads"
    export_dir: Path = PROJECT_ROOT / "data" / "exports"
    template_dir: Path = PROJECT_ROOT / "data" / "templates"
    knowledge_dir: Path = PROJECT_ROOT / "data" / "knowledge"
    # 投标人盖章/签字图片模板（本地保存，仅在导出时嵌入 docx）
    bidder_stamp_dir: Path = PROJECT_ROOT / "data" / "bidder" / "stamps"
    # 待填清单里逐处上传的签字/盖章图片（按项目隔离）
    fill_image_dir: Path = PROJECT_ROOT / "data" / "fills"
    # 体检渲染缓存：同一个 docx 只让 LibreOffice 渲一次（S2 那种 210 页的要 20 秒）
    render_cache_dir: Path = PROJECT_ROOT / "data" / "cache" / "render"

    # 解析阈值
    toc_line_ratio: float = 0.3  # 目录页：带页码点的行占比
    toc_min_lines: int = 5
    repeated_line_ratio: float = 0.6  # 跨页重复行 → 页眉页脚
    repeated_min_pages: int = 3
    section_max_title_len: int = 60
    font_heading_delta: float = 2.5  # 字号比正文中位数大多少算标题
    min_sections_from_regex: int = 3

    # 抽取
    extract_window_chars: int = 3000  # 单次调用最多送多少字
    extract_max_tokens: int = 4096  # 抽取输出条目较多，1600 容易截断并触发窗口二分

    # 生成与检查阈值
    # 章节写作：仅 llm 分支按该并发数并行调用模型；1 表示退回逐章串行
    generation_concurrency: int = 3
    price_tolerance: float = 1.02
    min_body_ratio: float = 0.4
    min_body_chars: int = 80
    check_max_issues_per_rule: int = 20
    price_sum_tolerance_ratio: float = 0.005
    self_damage_patterns: tuple[str, ...] = (
        "我公司无",
        "我司无",
        "本公司无",
        "不具备",
        "无法满足",
        "不能提供",
        "未参与",
        "放弃",
        "不满足",
        "达不到",
        "暂无",
        "缺失",
        "尚未取得",
    )
    placeholder_patterns: tuple[str, ...] = (
        "【待填写】",
        "【待补充】",
        "待填写",
        "待补充",
        "TODO",
        "XXX",
        "xxx",
        "×××",
        "＿＿",
        "____",
        "{{",
        "}}",
        "（待定）",
        "****",
    )

    # 大纲
    # 政府采购格式章常见 20+ 份必备表单（响应偏差表/简历表/承诺函等），上限要给表单留足位置：
    # 低于实际表单数时会把靠后的表单并进"其他格式与附件"（合并章没有内容），R01 会判必备章节缺失
    outline_max_sections: int = 40
    outline_min_sections: int = 15
    outline_words_llm: int = 900
    outline_words_template: int = 400
    outline_words_quoted: int = 0
    outline_words_placeholder: int = 120

    # 生成
    gen_max_tokens: int = 3000
    gen_section_retries: int = 1  # 单章写作超时/失败后重试次数，仍失败才降级为结构草稿
    gen_max_chars_ratio: float = 1.8  # 超过目标字数这个倍数就截断
    gen_banned_words: tuple[str, ...] = ("废标", "无效投标", "取消投标资格", "放弃投标")
    # 独立审查：与写作分开上下文的补充审查（不占 24 条规则编号）
    review_model: str = ""  # 留空则沿用 LLM_MODEL；填了则用独立模型
    review_max_tokens: int = 8192  # 审查输出最多 6 条 findings 的 JSON；4096 在章节多/问题多时会被截断
    agent_fix_max_tokens: int = 8192  # 修复子 Agent 输出补丁/重写 JSON，4096 在长章节仍可能被截断
    review_batch_chars: int = 9000
    review_max_findings_per_batch: int = 6
    review_max_findings_total: int = 18

    # Agent 自动化写标工作流与上下文预算
    agent_workflow_enabled: bool = True
    agent_max_iterations: int = 5
    agent_iteration_step: int = 1
    agent_hard_max_iterations: int = 12
    agent_max_tool_steps: int = 3
    agent_max_fix_attempts_per_finding: int = 2
    agent_max_tokens_per_run: int = 300000
    agent_max_wall_seconds: int = 1800
    agent_max_llm_calls_per_run: int = 120
    agent_max_no_progress_rounds: int = 2
    # 同一章节被修复子 Agent 连续改动的轮次上限：超过后自动冻结，避免“删了又加”的振荡循环。
    agent_max_section_fix_rounds: int = 2
    agent_full_auto_defer_residual: bool = True  # 全 AI 自动写标：残留项自动记录为待人工复核，不中断定稿
    agent_context_budget_tokens: int = 24000
    agent_compact_trigger_ratio: float = 0.65
    agent_working_memory_max_tokens: int = 1200
    agent_knowledge_top_k: int = 4
    agent_write_concurrency: int = 3

    libreoffice_bin: str = "soffice"
    libreoffice_timeout_seconds: int = 180
    # docx → PDF 渲染后端：auto（按 Word → WPS → LibreOffice 顺序尝试）/ word / wps / libreoffice
    render_backend: str = "auto"
    word_timeout_seconds: int = 180

    def ensure_dirs(self) -> None:
        for p in (
            self.data_dir,
            self.upload_dir,
            self.export_dir,
            self.template_dir,
            self.knowledge_dir,
            self.bidder_stamp_dir,
            self.fill_image_dir,
            self.render_cache_dir,
        ):
            p.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
