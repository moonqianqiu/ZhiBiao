# 智标（ZhiBiao）

[![CI](https://github.com/moonqianqiu/ZhiBiao/actions/workflows/ci.yml/badge.svg)](https://github.com/moonqianqiu/ZhiBiao/actions/workflows/ci.yml)

招投标文档智能处理平台：从招标文件读懂要求，生成结构完整的投标文件，并把每条检查结论追溯到原文页码与规则依据。

核心主张：**每条结论都能回到原文第几页、引哪条规则**。检查统一使用 `pass / must_fix / unverifiable` 三态，判不准就写“无法核验”，不猜测、不美化。

当前收口版本：`v0.8.4`（2026-12-23）。变更记录见 [CHANGELOG.md](CHANGELOG.md)，文档导航见 [docs/README.md](docs/README.md)，架构说明见 [docs/架构设计.md](docs/架构设计.md)。

![检查与交付](docs/screenshots/ui-check.png)

## 核心能力

- **读标与自检**：PDF 章节树、页文本与表格解析；六模块抽取台账、评审因素与格式清单；读标自检与澄清/更正附件字段对账。
- **标书生成**：否决条款定骨架 + 评分项映射章节，按照录 / 模板 / 占位 / 模型四分支写作；支持章节、段落、表格编辑与版本历史。
- **AI 自动化写标**：主控状态机串联准备 → 规划 → 写作 → 检查 → 独立审查 → 自动修复 → 复核 → 定稿，支持全 AI 自动写标、AI 辅助写标与中断恢复。
- **检查与复核**：24 条确定性规则三态检查、评分点响应矩阵、暗标与内部重复自检、与写作上下文分离的 AI 独立审查。
- **知识与资料**：多份投标人资料、企业素材库（关键词 + 可选 bge-m3 语义检索）、段落级 AI 改写、技术参数对照与产品参数库。
- **多用户与导出**：本地多账号与角色权限、用量与审计；docx 导出、自查表、导出历史、模板样式与页码/目录核对；已有标书体检。

## 工作流程

```text
上传招标文件
  → 解析 / 章节切分 / 表格提取
  → 按需 OCR（手动确认后只处理无文本层扫描页）
  → 六模块抽取 + 读标自检 + 澄清附件对账
  → 大纲生成（否决条款 + 评分项映射）
  → 逐章写作 / 编辑 / AI 改写
  → 24 条规则检查 + 暗标与内部重复自检 + AI 独立审查
  → AI 自动修复与复核（可选）
  → docx 导出 + 自查表 + 导出历史
```

已有标书体检是独立入口：上传已有 `.docx`，复用同一套规则与暗标扫描，不反向生成标书。

## 技术栈

| 层 | 选型 |
|---|---|
| 后端 | Python 3.14（uv）、FastAPI、Pydantic v2、SQLAlchemy 2.0、Alembic |
| 数据 | 本地 PostgreSQL 17.5（端口 5433），不使用 Docker |
| 文档处理 | PyMuPDF、pdfplumber、python-docx；PDF 渲染使用 WPS COM（`auto` 顺序 Word → WPS → LibreOffice，微软 Office COM 不作为支持路径） |
| 模型接入 | OpenAI 兼容网关；可选 bge-m3 语义匹配与 PaddleOCR-VL 扫描页 OCR（默认关闭，需显式授权） |
| 前端 | React 19 + Vite + TypeScript，无第三方 UI 组件库 |
| 验证 | pytest 单元测试、离线规则评测、Playwright 页面冒烟 |

## 目录结构

```text
app/
  api/           FastAPI 路由、认证中间件与请求模型
  agent/         AI 自动化写标：编排状态机、写作/审查/修复、上下文与运行存储
  services/      流水线、任务队列、资料、模板、知识库、OCR、检查报告、审计与用量
  parsing/        PDF 解析、章节切分、表格与清洗
  extraction/     六模块抽取与校验
  outline/        大纲与评分项映射
  generation/     四分支逐章写作与后处理
  review/         独立审查
  rules/ checks/  24 条规则与三态检查
  selfcheck/      读标自检与暗标/内部重复检查
  export/ docx/ docx_in/  导出、模板、渲染与既有标书解析
  core/ llm/      数据模型、仓储、配置、日志、模型客户端与提示词
frontend/         React 页面
tests/ e2e/ eval/ 单元测试、页面冒烟、离线评测
deploy/local/     本地 PostgreSQL 与启动脚本
docs/             文档导航、架构设计、界面截图与样例图
```

## 快速开始

```powershell
# 1. 安装依赖
uv sync

# 2. 准备本地 PostgreSQL 17.5（端口 5433）
pwsh deploy/local/pg.ps1 init
pwsh deploy/local/pg.ps1 start
pwsh deploy/local/pg.ps1 createdb

# 3. 配置环境变量（模型与可选第三方能力见 .env.example）
Copy-Item .env.example .env

# 4. 初始化数据库
uv run python -m app.cli migrate

# 5. 构建前端（之后由后端直接托管）
cd frontend; npm install; npm run build; cd ..

# 6. 启动 API + 内置 worker，访问 http://127.0.0.1:8000
uv run python -m app.cli serve --port 8000
```

也可以执行 `pwsh deploy/local/start.ps1` 一键完成数据库检查、迁移并启动服务。

- 首次打开页面会引导创建管理员；也可用 `uv run python -m app.cli user create --username admin --role admin`。
- 导出与体检的 docx → PDF 渲染推荐在 `.env` 中设置 `RENDER_BACKEND=wps`；`auto` 会按 Word → WPS → LibreOffice 顺序尝试。
- 提交前自检：`pwsh deploy/local/check.ps1`（ruff + 全量单测 + 前端构建）。

## 文档与验证

- [项目文档导航](docs/README.md)
- [架构设计](docs/架构设计.md)
- [Agent 写标工作流](docs/Agent写标工作流.md)
- [真实招标测试复盘](docs/真实招标测试复盘.md)
- [决策与演进记录](docs/决策与演进记录.md)
- [界面截图](docs/screenshots/)（本文档仅展示部分，完整页面截图见目录）
- [样例素材](docs/assets/samples/)
- [更新日志](CHANGELOG.md)
- 单元测试：`uv run pytest tests/unit -q`；离线评测：`uv run python eval/run_eval.py`；页面冒烟见 `e2e/`。

## 已知边界

- 不做在线 Word 编辑器、多人实时协作、全网/跨投标人查重、多标段（一标一档）。
- 扫描件 OCR 为按需兜底，只处理无文本层页面，需部署开关与单次确认双重授权；复杂表格可能识别错字，不用于印章判断。
- 语义匹配命中的评分项只标“疑似”，不直接判通过；缺证据时规则返回“无法核验”并说明原因。
- 投标人资料默认内置 `id=1` 的默认资料，不可修改或删除，可查看和复制作为模板；其他资料支持新建、复制、重命名、删除并按项目绑定。
- 本地多用户分管理员 / 编辑者 / 只读访客三档；只读访客仅可查看与下载，不可写操作。
- 导出会清空文档核心属性，并在渲染后核对页码与更新目录域；缺少可用渲染后端时目录页面可能由 Word 打开后更新。

## 界面预览

**项目总览与决策摘要**

![项目总览](docs/screenshots/ui-decision.png)

**大纲与正文编辑**

![大纲与正文](docs/screenshots/ui-outline.png)

**企业素材库**

![企业素材库](docs/screenshots/ui-knowledge.png)

更多页面见 [docs/screenshots/](docs/screenshots/)。