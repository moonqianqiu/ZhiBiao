# 智标（ZhiBiao）

[![CI](https://github.com/moonqianqiu/ZhiBiao/actions/workflows/ci.yml/badge.svg)](https://github.com/moonqianqiu/ZhiBiao/actions/workflows/ci.yml)

招投标文档智能处理平台：**招标文件解读 → 澄清答疑对账 → 标书生成 → 企业素材库（RAG）→ 合规检查与暗标自检 → 段落级改写 → docx 输出 → 一页纸决策单**。

核心主张只有一条：**每条结论都能回到原文第几页、引哪条规则**。检查结果分 `pass / must_fix / unverifiable` 三态，判不准就写"无法判定"，不猜测、不美化。

版本变更见 [CHANGELOG.md](CHANGELOG.md)，发布包与说明见 [Releases](https://github.com/moonqianqiu/ZhiBiao/releases)。

![检查与交付：三态筛选、导出 docx、下载成品、导出自查表](docs/screenshots/ui-check.png)

## 1. 产品链路

```
上传招标 PDF
  → ① parse     章节树 + 每页文本 + 表格坐标
  → ② extract   六模块抽取 → 台账 / 评审因素（带类型：评分、否决、规则）/ 格式清单（带页码与原文）
  → ②' selfcheck 读标自检：限价／工期／截止时间／项目名前后不一致的地方单独列出来
  → ②'' clarify 澄清答疑对账：澄清／更正／答疑／附件说明 PDF 独立入库并保留页码，按字段与主文件台账对账（冲突／一致／无法核验）
  → ③ outline   否决条款定骨架 + 评分项映射章节
  → ④ generate  逐章四分支写作（照录 / 模板 / 占位 / 模型），模型分支自动检索企业素材库并记录引用
  → ④' edit     页面补占位、改段落与表格，保存即重算检查
  → ④'' rewrite 段落级扩写 / 润色 / 缩写 / 重写：先出原文 vs 新文 diff，确认后写回并存入版本历史
  → ④''' ops    用量看板（按天 / 模型 / 阶段 / 项目 / 用户）与审计日志（谁在什么时候改了什么）
  → ④'''' auth  本地多用户：管理员 / 编辑者 / 只读访客，项目归属、首次初始化引导与操作留痕（不做实时协作）
  → ⑤ check     24 条规则三态检查，有 blocker 不许导出；读标台账提供评分点响应矩阵
  → ⑤' anonym   暗标与内部重复自检：作者/修订/隐藏文字/白色字体/页眉 Logo/同文档重复段落
  → ⑥ export    docx（封面、目录页码、页眉页脚、表格还原；自动清空作者等核心属性）
  → ⑥' report   自查表 docx（三态结论、必须修、无法核验原因、待填清单）
  → ⑥'' brief   一页纸决策单：风险条、截标倒计时、三态汇总、评分覆盖、废标红线，支持打印/存 PDF 与原文跳页
  → ⑦ bidcheck  标书体检：传一份别人做好的 docx，同一套规则跑一遍（可选对照招标文件，同时做暗标扫描）
```

本期**不做**：扫描件 OCR、全网/跨投标人查重、多人实时协作（仅做本地多账号与角色，不做评论/分派/同时编辑）、在线 Word 编辑器、多标段（一标一档）；后续路线见 `docs/plans/2026-12-18-功能路线图与实施计划.md`。澄清／更正／答疑／附件说明已支持，见 ②''。

## 2. 技术栈

| 层 | 选型 |
|---|---|
| 后端 | Python 3.14（uv）、FastAPI、Pydantic v2、SQLAlchemy 2.0 |
| 数据 | PostgreSQL 17.5 便携版（JSONB），端口 5433，库 `zhibiao` |
| 解析 | PyMuPDF（文本/坐标/书签）、pdfplumber（表格） |
| 生成 / 导出 | openai SDK 指向兼容网关、python-docx；需要真实分页时渲染 PDF（Windows 优先 Word COM，其次 LibreOffice headless） |
| 前端 | React 19 + Vite + TypeScript（首次初始化 / 登录 / 首页 / 台账与响应矩阵 / 大纲与段落改写 / 检查与暗标自检 / 澄清答疑 / 一页纸决策单 / 投标人资料与素材库 / 用量与审计 / 用户管理 / 标书体检 / 回收站，无 UI 库） |
| 账号与权限 | 本地账号（PBKDF2-SHA256 密码哈希）+ 服务端会话（httpOnly Cookie，库内只存 token 哈希）；`admin` / `editor` / `viewer` 三档角色，项目按 `owner_id` 归属 |
| 知识库 | 文档入库切块（PDF/DOCX/TXT/MD）、关键词检索；可选 bge-m3 向量语义检索（默认不调用第三方） |
| 测试 | pytest（任务队列、计量、版本、取消、导出历史、项目删除与回收站、审计、知识库、段落改写、附件与对账、多用户与权限用真实 PG，其余不打网络） |
| 部署 | 本地进程：uv 虚拟环境 + 便携版 PostgreSQL，不使用 Docker |

## 3. 目录结构

```
app/
  main.py            FastAPI 实例、静态页托管
  cli.py             parse / extract / outline / gen / load / check / export / user / serve / worker
  config.py          pydantic-settings，路径锚定项目根
  core/              db、models（业务表、用户与会话、审计、知识库、改写建议）、repo（落库）
  api/               auth_middleware、routes/auth、routes/users、routes/tenders、routes/jobs、routes/bidder、routes/bidcheck、routes/monitor、routes/knowledge、routes/documents、schemas
  services/          jobs（原子领取/心跳/回收）、pipeline（六阶段编排/单章编辑/段落改写/回填）、worker、auth（密码/会话/权限）、usage、audit、knowledge、anonymity（暗标与内部重复）、matrix（评分响应矩阵）、decision（一页纸决策单）、documents（项目附件入库/解析/删除）、clarify（澄清答疑跨文件对账）、placeholders、fill、tenders
  parsing/           pdf、tables、clean、sections、blocks
  extraction/        六模块路由、提示词、校验
  outline/           否决条款骨架 + 评分项映射
  generation/        四分支、逐章调度、后处理、blocks
  rules/             base / registry / catalog（r01–r24）
  checks/            runner、build_context、report
  export/            docx 版式、公司模板（只继承样式）、渲染后端（render：Word COM / LibreOffice）、目录页码、自查表（report_docx）
frontend/            Vite + React 页面（含登录/初始化、用户管理、用量与审计、素材库、段落改写弹窗）
tests/               单测（parsing / extraction / rules / outline / generation / export / checks / services）
eval/                离线评测脚本与报告（run_eval.py、reports/）
demo/                成品 docx、自查表、预览 PDF/PNG、界面截图、knowledge/ 演示素材、clarifications/ 演示澄清答疑 PDF
tools/               seed_demo_knowledge.py（导入演示素材）、make_demo_clarifications.py（生成演示澄清答疑 PDF，可重复执行）
samples/             2 份真实招标文件
e2e/                 页面级冒烟（Playwright：只读 59 项 / --bidcheck 79 项 / --full 全链路）
docs/                范围、模块设计、决策记录、阶段验收
deploy/local/        pg.ps1、start.ps1、check.ps1、preview_docx.ps1
```

## 4. 进展

| 阶段 | 内容 | 状态 |
|---|---|---|
| T01–T02 | 环境、PDF 解析、章节切分、表格 | 完成 |
| T03–T04 | 六模块抽取、24 条规则框架 | 完成 |
| T05–T06 | 大纲、逐章生成与后处理 | 完成 |
| T07 | blocks 结构、docx 导出、版式打磨 | 完成 |
| T08 | 全链路落库（pages / 台账 / sections / issues） | 完成 |
| T09 | 任务队列（原子领取、心跳、SSE）+ React 四页面 | 完成 |
| T10 | Alembic 基线、`runs` 调用计量、单章重跑 | 完成 |
| T11 | 章节手工编辑（段落 + 表格单元格）、待填清单 | 完成 |
| T12 | 章节版本历史（最近 20 版）、`version` 乐观锁 | 完成 |
| T13 | 投标人资料库、待填清单半自动回填 | 完成 |
| T14 | 段落增删/排序、表格加减行列、章节标题编辑 | 完成 |
| T15 | 单章重跑异步化（`kind=section` + SSE） | 完成 |
| T16 | 抽取模块分段重跑（`kind=extract`，按 basic/scoring/reject 合并台账） | 完成 |
| T17 | 待填清单逐条填入（行内编辑 + `version` 乐观锁 + `source=fill` 快照） | 完成 |
| T18 | 补齐 R02–R23 共 18 条规则、离线评测 10/10、S1 页眉清洗 | 完成 |
| T19 | 报价录入：R15 限价 / R16 分项合计从无法核验变为可判定 | 完成 |
| T20 | 业绩/人员素材库、技术参数对照：R10–R12 接入结构化数据 | 完成 |
| T21 | 导出后渲染 PDF 扫页脚页码：R19 由“永远无法核验”变为可判定；S2 补录报价 | 完成 |
| T22 | 导出改为后台任务（`kind=export`），页面显示进度、完成后给成品下载，核对页码后自动刷新检查 | 完成 |
| T23 | 排队中的任务可取消（`POST /api/jobs/{id}/cancel`）；运行中从 T28 起可请求停止 | 完成 |
| T24 | R23 改为强信号判定（区县级地名 + 项目/工程，业绩白名单），S1/S2 转 pass，剩 1 条无法核验 | 完成 |
| T25 | 正文变更后导出页码证据标 stale，R19 不再对旧成品说“通过” | 完成 |
| T26 | 公司模板：上传 .docx 只继承样式与页边距，换模板后页码证据同步失效 | 完成 |
| T27 | 导出历史：每次导出各留一份（最近 10 份），可按登记的文件名下载旧版 | 完成 |
| T28 | 运行中的任务可请求停止（阶段边界生效），整本流程中止后退回“已上传” | 完成 |
| T29 | 导出历史可删单条、可清理旧版、标出“最新”；删掉被核对的那份会让 R19 回到无法核验 | 完成 |
| T30 | 一键启动 `deploy/local/start.ps1`；空库冷启动演练（72 页 → 20 章 → 24 条 → 导出全通） | 完成 |
| T31 | 全仓代码复审：ruff / vulture / tsc 扫描，清 6 处未用符号，R21/R24 聚合句抽公共函数 | 完成 |
| T32 | 页面级冒烟入库（`e2e/`）：只读 24 项、`--full` 全链路 27 项 | 完成 |
| T33 | `DELETE /api/tenders/{id}`（有任务在跑时 409）+ 冒烟 `--full` 跑完自清，30 项全过 | 完成 |
| T34 | 回收站：软删只打 `deleted_at`、可恢复；彻底删除才清盘；首页删除入口 + `/recycle` 页面 | 完成 |
| T35 | 检查报告导出：`GET /api/tenders/{id}/check/report` 把三态结论、必须修、无法核验原因、待填清单导成 docx 自查表（不进导出历史） | 完成 |
| T36 | 检查项定位到章节：`issues.locations` 存逐处章节与线索，检查页展开「N 处位置」可跳到大纲对应章并自动展开 | 完成 |
| T37 | 云端 CI 复通：绕开不支持 SHA-256 的 `actions/checkout`，改 `git init --object-format=sha256` + `git fetch`，后端（pytest/ruff/迁移）与前端（tsc/vite）双绿 | 完成 |
| T38 | 读标自检：招标文件自身的矛盾单独列一份（限价、工期、截止与开标时间、项目名与编号），页面显示“几页里核到几处取值” | 完成 |
| T39 | 既有标书体检：上传别人做好的 .docx，同一套 24 条规则跑一遍（可对照招标文件），只存结论不存原文；渲染 PDF 后每条结论能落到“第几页”，页脚页码也顺手核了（R19） | 完成 |
| T40 | 第三方能力配置化：`.env` 里配硅基流动免费模型，向量（`bge-m3`）给 R03 补语义兜底，视觉（`PaddleOCR-VL`）客户端与 `ai-probe` 自检命令就绪 | 完成 |
| T41 | 拿到 key 实测后改口径：向量只给“疑似”（R03 降为无法核验，不判通过）；OCR 拿不到印章，不接线；印章改本地红章检测，R21 用它抵扣已盖章的章 | 完成 |
| T42 | 语义匹配的数据出境加双闸门：部署开关 `AI_ALLOW_TEXT_EGRESS` + 每次上传显式勾选（默认不勾），页面按 `capabilities` 决定显不显示 | 完成 |
| T43 | 三份仿真标书压测：无样式件切章从 19 章炸到 46 章，改成“有第X章就只按它切”；R24 不再把签字盖章下划线当占位符，R23 跳过业绩章 | 完成 |
| T44 | 体检链路进无人值守冒烟（`--bidcheck` 17 项，跑完删记录）；LibreOffice 渲染按内容哈希缓存，S1 体检 17.8s → 0.6s | 完成 |
| T45 | R03 按分值过滤：没抽到分值的评分项（多半是否决条款/评审规则）不再判“缺章节”，降为“无法核验”并写明原因；S1 三态 17/5/4 → 17/2/7，零漏报 | 完成 |
| T46 | 抽取侧给评审因素分类型（`kind`：评分 / 否决 / 规则）+ 迁移 + 台账「类型」列；R03、大纲、R10–R12 只看评分项，否决条款不再出「无法核验」行，S1 体检三态 17/2/7 → 18/2/4 | 完成 |
| T47 | 审计日志 + 用量看板：关键操作写入 `audit_logs`（项目删除后日志仍保留）；`/monitor` 页面展示调用量、token、耗时、按模型/阶段/项目分布与审计筛选分页 | 完成 |
| T48 | 企业知识库/RAG：素材上传入库（PDF/DOCX/TXT/MD）→ 切块保留标题页码 → 默认本地关键词检索、可选 bge-m3 语义检索；写作与段落改写自动引用并保存来源快照；投标人资料页新增「素材库」tab | 完成 |
| T49 | 段落级 AI 改写：大纲编辑页对单段做扩写/润色/缩写/重写，支持目标字数、补充要求与素材引用；任务队列 + SSE 生成预览，diff 确认后应用，写入版本历史（`source=rewrite`）并重算检查 | 完成 |
| T50 | 暗标元数据与内部重复自检：独立检查包（不占 24 条规则编号），扫描作者/单位属性、正文与页眉页脚公司名/Logo、隐藏文字、白色字体、批注、修订痕迹与同文档重复段落；导出自动清空核心属性；检查页与标书体检页展示 | 完成 |
| T51 | 评分点响应矩阵：台账新增「响应矩阵」tab，把 `kind=score` 评分项映射到章节并显示状态、关键词覆盖率、关联 R03/R10–R12 与原文页码；只读汇总，不修改规则结论 | 完成 |
| T52 | 一页纸决策单 + 原文跳页：汇总风险条、截标倒计时、三态统计、评分覆盖、废标红线、关键台账与暗标摘要，支持打印/另存 PDF；检查/台账/矩阵/决策单页码可弹出原文摘录高亮并跳招标 PDF 对应页 | 完成 |
| T53 | 本地多用户管理：`users` / `user_sessions` 表 + `tenders.owner_id` 项目归属；`admin` / `editor` / `viewer` 三档角色；首次初始化引导、登录/登出、管理员用户管理页、审计记录实际操作人、用量按用户聚合；不做协作 | 完成 |
| T54 | 项目附件与澄清答疑对账：澄清/更正、答疑、附件说明 PDF 独立入库并保留页文本与章节（`tender_documents` / `document_pages` / `document_sections`）；对 8 个字段（截止时间、预算、最高限价、保证金、投标有效期、工期、项目编号、名称）与主文件台账逐条比对，输出冲突 / 一致 / 无法核验三态；新增「澄清答疑」页与原文页弹窗 | 完成 |

验收记录在 `docs/reviews/`，范围见 `docs/v0.1_范围与验收.md`。

## 5. 快速开始

```powershell
# 依赖（uv 会自动使用 .python-version 里的 3.14）
uv sync

# 数据库：复用同级 services 下的便携版 PostgreSQL，独立集群 + 5433 端口
pwsh deploy/local/pg.ps1 init
pwsh deploy/local/pg.ps1 start
pwsh deploy/local/pg.ps1 createdb
Copy-Item .env.example .env   # 填 LLM_BASE_URL / LLM_API_KEY / LLM_MODEL
# 可选的第三方能力（默认关，不填 AI_API_KEY 就整块不生效）：
#   AI_BASE_URL / AI_API_KEY / EMBED_MODEL（R03 语义兜底）/ OCR_MODEL（扫描件、印章）
#   语义匹配会把标书正文发出去：AI_ALLOW_TEXT_EGRESS=false 可整体禁用；即便为 true，
#   每次体检也要在页面勾选“允许发到第三方”，不勾只按字面匹配
#   配好后用 uv run python -m app.cli ai-probe --pdf <招标文件> --page 3 自检一遍

uv run python -m app.cli migrate   # Alembic 升级到最新（空库也能建全表）

# 账号：首次打开页面会引导创建管理员；也可以用命令行初始化 / 查看 / 重置密码
uv run python -m app.cli user create --username admin --role admin
uv run python -m app.cli user list
uv run python -m app.cli user reset-password --username admin

# 可选：导入演示素材（历史标书 / 技术方案 / 售后 / 产品手册 / 案例 / 资质模板，均为演示占位）
uv run python tools/seed_demo_knowledge.py

# 前端：构建后由 API 直接托管
cd frontend; npm install; npm run build; cd ..

# 导出校验 / 体检的 docx→PDF 渲染：默认 auto（Windows 优先本机 Word，其次 LibreOffice）
# 不想装 LibreOffice 时什么都不用配；也可用 RENDER_BACKEND=word|libreoffice 强制指定

# 起 API + 内置 worker，浏览器打开 http://127.0.0.1:8000
uv run python -m app.cli serve --port 8000

# 或者一条命令：检查/启动 PG、等就绪、跑迁移，再起服务
pwsh deploy/local/start.ps1
```

冷启动演练（空库从头跑一遍全流程的结果与数字）见 `docs/reviews/2026-12-14-T30_冷启动演练.md`。

开发前端时用 `npm run dev`（5173，`/api` 反代到 8000）。

提交前自检一条命令：

```powershell
pwsh deploy/local/check.ps1              # ruff + 全量单测 + 前端构建，约 1 分钟
pwsh deploy/local/check.ps1 -SkipFrontend
```

## 6. 验收与评测

- 24 条规则全部落为独立文件，`python -m app.cli rules` 可列出；S1、S2 均为 21 pass / 2 must_fix / 1 unverifiable / 0 blocker（已录入示例报价、素材库、S2 技术参数，并做过导出页码核对）。剩下的无法核验：S1 是 R12（服务类标书没有技术参数章节），S2 是 R05（招标文件本身以交易系统生成编号为准）。
- 离线评测：`uv run python eval/run_eval.py`。在 S1 成稿上逐个埋 10 个缺陷，目标规则召回 10/10，额外规则命中 0；报告写到 `eval/reports/rules.md`。
- 页面级冒烟：`cd e2e; npm install; node smoke.mjs`（只读 59 项断言，约 30 秒；`--bidcheck` 合计 79 项，上传仿真标书 → 校验红章、暗标自检、渲染缓存与 R03 无分值过滤 → 删记录，约 1 分钟；`--full` 需 `ZHIBIAO_PDF` 指向一份 PDF，走上传 → 检查 → 彻底删除的自清链路）。默认用 `admin / Zhibiao@2026` 登录，可用环境变量 `ZHIBIAO_USER` / `ZHIBIAO_PASSWORD` 覆盖；空库首次运行会自动初始化管理员。见 `docs/reviews/2026-12-14-T33_无人值守冒烟.md`。
- 三态口径：缺数据就 `unverifiable` 并写原因，不把“算不准”算成通过；规则补全见 `docs/reviews/2026-12-09-T18_规则补全与离线评测.md`，报价录入见 `docs/reviews/2026-12-09-T19_报价录入与R15R16判定.md`，素材库见 `docs/reviews/2026-12-09-T20_素材库与技术参数对照.md`，页码核对见 `docs/reviews/2026-12-13-T21_页码核对与报价补录.md`，导出任务化见 `docs/reviews/2026-12-13-T22_导出任务化.md`，任务取消见 `docs/reviews/2026-12-13-T23_任务取消.md`，R23 见 `docs/reviews/2026-12-13-T24_R23其他项目名称.md`，页码证据失效见 `docs/reviews/2026-12-13-T25_正文变更页码证据失效.md`，公司模板见 `docs/reviews/2026-12-13-T26_公司模板.md`，导出历史见 `docs/reviews/2026-12-14-T27_导出历史.md`，运行中停止见 `docs/reviews/2026-12-14-T28_运行中任务停止.md`，历史管理见 `docs/reviews/2026-12-14-T29_导出历史管理.md`，冷启动演练见 `docs/reviews/2026-12-14-T30_冷启动演练.md`，代码复审见 `docs/reviews/2026-12-14-T31_代码复审与简化.md`，页面冒烟见 `docs/reviews/2026-12-14-T32_页面级冒烟.md`，无人值守冒烟见 `docs/reviews/2026-12-14-T33_无人值守冒烟.md`，回收站见 `docs/reviews/2026-12-14-T34_回收站.md`，自查表见 `docs/reviews/2026-12-14-T35_自查表导出.md`，检查项定位见 `docs/reviews/2026-12-14-T36_检查项定位到章节.md`，云端 CI 复通见 `docs/reviews/2026-12-15-T37_云端CI复通.md`，读标自检见 `docs/reviews/2026-12-15-T38_读标自检.md`，标书体检见 `docs/reviews/2026-12-15-T39_既有标书体检.md`，数据出境双闸门见 `docs/reviews/2026-12-15-T42_数据出境双闸门.md`，第三方能力配置化见 `docs/reviews/2026-12-15-T40_第三方能力配置化.md`，印章检测与语义降级见 `docs/reviews/2026-12-15-T41_印章检测与语义降级.md`，仿真标书压测见 `docs/reviews/2026-12-15-T43_仿真标书压测.md`，体检链路冒烟与渲染缓存见 `docs/reviews/2026-12-15-T44_体检链路冒烟与渲染缓存.md`，R03 按分值过滤见 `docs/reviews/2026-12-16-T45_R03按分值过滤.md`。

## 7. 已知限制

- 扫描件不做 OCR，无文本层直接拒绝并提示人工。
- 目录页码靠渲染回填：渲染后端默认 auto（Windows 优先 Word COM，其次 LibreOffice）；两者都没有时目录退化为只留 TOC 域（Word 打开自动更新），页码误差 ±1 页。页脚 `NUMPAGES` 在 LibreOffice 里显示 N+1（Word 渲染与 Word 打开均正确），规则只校 N。
- 迁移已接 Alembic（基线 `05c1389a0982`）；`initdb --drop` 只用于本地重置，改表一律新增 revision。
- 仓库对象格式是 **SHA-256**，`git clone` 到这类仓库至今不被 git 支持（`actions/checkout` 会报 `mismatched algorithms: client sha1; server sha256` 或 `couldn't find remote ref <64位sha>`）。CI 因此不用 checkout，改为 `git init --object-format=sha256` + `git fetch` 手动取代码，见 `.github/workflows/ci.yml`；本地 `deploy/local/check.ps1` 仍然保留，用于提交前快跑。
- `must_fix` 不等于 blocker：只有 blocker 拦导出，页面会提示还有多少条建议先修。
- 读标自检只查**能复算**的字段（限价、保证金、工期/质保/有效期、截止与开标时间、项目名与编号），
  不查语义矛盾（一处说否决、一处说扣分）；表格里只写数字不写单位（如“工期 218”）取不到；
  名称检查宁可漏报也不把空白表单当矛盾。页面同时显示“核到几处取值”，全 0 表示没扫到而不是文件干净。
- 标书体检只读文本，页码要靠渲染：上传时先把 docx 渲一份 PDF（Windows 优先 Word COM，其次 LibreOffice；首次约 20 秒，同一文件按内容哈希缓存），
  再按书签把章节落到页上——标题对不上时退回全文搜索，页脚印了「第 N 页」就用页脚号，否则给 PDF 页序；
  渲染失败（没有可用后端、超时）不给页码，结论照常出，页面标注“这次没算出页码”。
  封面不编页码，所以“封面及未编号内容”一章没有页码。R19（页脚页码是否从 1 起、是否连续）在体检里也用这次渲染判：
  渲出来就视为核对过，封面允许没有页码；渲染失败时 R19 退回“无法核验”，不冒充通过。
- 标书体检不按字数卡：外部标书没有目标字数，格式章、容器章本来就短；“只有标题没有正文”的章不判缺陷
  （容器章和漏写从文本上分不出来），只在页头提示“其中 N 章只有标题”，由人判断；
  R03 只核对抽取分类为 `score` 的评分项：抽取阶段给评标办法每一行打了 `kind`（评分 / 否决 / 规则），
  否决条款（形式、资格、响应性评审）和评标程序说明不需要写章节应答，不进 R03、也不算无法核验；
  S1 的 21 条评审因素里只有 7 条是评分项，台账「评审因素」按类型标注；
  `score` 却没抽到分值的条目仍降为无法核验并写明原因，不判缺章节（老数据没有 `kind` 时也落这条兜底）；
  R03 少了映射表，改为按评分因素字面估（整串命中，或 2 字词块命中 ≥2），宁可少报；
  有分值却找不到章节的照旧判必须修（零点不漏），S1 三态因此从 17/2/7 变为 18/2/4（R03 通过，必须修只剩 R21、R24）；
  配了 `AI_API_KEY` 时，字面没落上的评分项再按 `bge-m3` 向量比一遍，但语义只给“疑似”——
  该条降为无法核验并点出相似章节，不判通过（真实标注上 AUC 只有 0.73，0.62 阈值下误配 7%）；
  印章用本地像素识别（红章、章页区间、两章挤一页不抵扣），只作证据不判真伪；黑白扫描、蓝色章会漏。
  扫描件仍不 OCR：`PaddleOCR-VL` 实测拿不到印章判断、表格错字多，客户端与 `ai-probe` 留着待用。
- 一次只处理一个招标文件；单章与抽取模块都可以单独重跑。
- `runs` 记录 token 与耗时，但没有费用字段，多模型价格表未接。用量看板按 `Asia/Shanghai` 时区按天聚合，空日期补零，并按项目归属聚合到用户（未归属项目记为「未归属」）；审计日志覆盖登录/退出/初始化/用户管理、上传、重跑、章节编辑/恢复、填入、自动回填、导出、模板、体检、知识库上传/更新/删除/向量化、任务完成/失败/取消等操作，自动记录实际操作人（`actor_id` + 显示名），项目彻底删除后日志仍保留。
- 本地多用户只负责身份、项目归属与操作留痕，不做评论、任务分派、同时编辑、审批流、通知或租户隔离：账号由首次启动引导或管理员创建，不开放自助注册；密码用 PBKDF2-SHA256 加盐哈希，会话存在服务端（Cookie 为 httpOnly + SameSite=Lax，库内只存 token 哈希，默认 7 天有效，`SESSION_TTL_HOURS` 可配，HTTPS 部署时设 `COOKIE_SECURE=true`）。管理员可见并管理全部项目与账号；编辑者只看到自己的项目和历史未归属项目（多用户上线前的旧项目 `owner_id=NULL`，各编辑者均可见）；只读访客可查看全部项目、下载与改自己的密码，不能写入；点击顶栏用户名可修改自己的密码，管理员也可在用户管理里重置；删除用户后名下项目转为未归属，历史审计保留。若需要把历史项目归给某位编辑者，目前需在数据库中设置 `tenders.owner_id`，页面暂未提供转移入口。
- 企业素材库（「投标人资料」页 →「素材库」tab）：只收文本型 PDF / DOCX / TXT / MD，单文件 ≤ 32 MB、最多 2000 片，按 sha256 去重；扫描件不 OCR，会提示无法提取文本。检索默认走本地关键词 + 中文二元组匹配，不会把素材内容发给第三方；只有手动点击「向量化」或勾选「语义检索」且部署允许 `AI_ALLOW_TEXT_EGRESS` 时，才调用 `bge-m3`，向量以 JSONB 存在 `knowledge_chunks.embedding`（未引入 pgvector），失败自动退回关键词检索。写作与段落改写只做本地关键词召回，可能关键词未命中而不引用素材，不会编造来源；引用快照保存在 `sections.citations`。
- 段落级 AI 改写（大纲编辑页文本段落 →「✨ AI 改写」）：仅支持文本段落，表格需手工编辑；扩写/缩写可指定 40–4000 字目标字数，润色/重写保持篇幅；生成结果先展示原文 vs 建议 diff，应用时才替换段落并写入版本历史（`source=rewrite`）和 `sections.citations`，保存旧版快照并重算检查；章节版本已变化（`version` 不一致）或原段落内容已变化时应用返回 409，需重新生成。有未保存的手工编辑时按钮会禁用，避免覆盖本地草稿。改写依赖 LLM 配置，任务队列 + SSE 执行，同一项目同时只允许一个任务。
- 单章重跑、抽取分段、导出都走任务队列 + SSE；同一招标文件同时只允许一个任务；排队中的任务可以直接取消；运行中的任务可以请求停止，worker 在阶段边界（一次模型调用、一章、一次导出）生效，导出已经写完时不再响应取消、照常登记成品。
- 暗标与内部重复自检是独立检查包，不占 R01–R24 编号、也不拦导出：本地解析 docx（作者/最后修改人、文档属性公司/管理者、正文与封面公司名、页眉页脚公司名/图片、隐藏文字 `w:vanish`、白色字体、批注、修订痕迹），并比对同文档 40 字以上段落的完全重复/高相似（二元组 Jaccard ≥ 0.72，最多 700 个候选段、20 组）。公司名比对依赖「投标人资料」里的公司名称，未配置时会明确提示跳过；只查同一文档内部，不做全网/跨投标人查重；导出时已自动清空核心属性，若模板仍带 Company/Manager 会如实提示。
- 评分点响应矩阵只汇总 `kind=score` 的评分项：状态口径与 R03 / R10–R12 一致（未映射且有分值为必须修、无分值为无法核验、程序说明为不需应答），关键词覆盖率只是“正文有没有出现评分因素相关词”的提示，不等同于评委打分；总分与 100 分不一致时只提示核对，不判错。
- 一页纸决策单为实时只读汇总，打印/存 PDF 走浏览器打印（已做 A4 打印样式）；截止时间支持常见中文/ISO 日期时刻，解析失败时保留原文并提示人工确认，不猜日期。原文跳页接口 `GET /api/tenders/{id}/pdf` 内联返回原件，前端以 `#page=N` 打开对应页，同时用 `GET /api/tenders/{id}/pages/{n}` 展示该页文本并高亮引用片段；扫描件没有文本层时只能跳页，无法高亮。
- 章节编辑支持增删段落、调整顺序、表格加减行列和改标题；不能插入/删除整章，也不能合并单元格。
- 章节保存用 `version` 乐观锁，冲突返回 409；历史保留最近 20 版，整体重跑会清空历史。
- 待填清单按占位符逐空位扫描：每个空独立成条（`occurrence` 区分同段同 pattern），日期模板与多行文本单独处理。支持逐条填入和「预览并回填」：先 dry-run 统计覆盖率并列出每条建议（来源、置信度、可改值），勾选后只回填所选空位并重算检查；签字盖章类只填文字，仍需人工补签。
- 24 条规则里 R10–R12 依赖业绩/人员底稿与技术参数对照表；R05 依赖台账抽到项目编号；R23 只认“区/县/镇 + 项目/工程”这类强信号，把业绩底稿里的项目名当白名单，业绩/案例/合同章整章跳过（列别家项目是标准写法）；这些场景缺数据时返回 `unverifiable` 并给原因。R10/R11 在「投标人资料」页的业绩/人员分区维护，R12 在检查页「技术参数对照」录入，R19 在导出时勾选「核对页码」。
- 每次导出各留一份成品（最近 10 份，文件名带时间戳），可在检查页删单条、一键清理旧版（默认保留最新）；删掉被核对页码的那份，`export_check` 一起清掉、R19 回到“无法核验”。导出可选用公司模板：只继承字体字号、纸张与页边距，页眉沿用模板公司标识、页脚统一为页码，模板正文不进成品；换模板会标记页码证据失效。R21/R24 按“多个章节”聚合成一条，避免检查页被几十条占位符刷屏；具体位置在待填清单里逐条处理。签字盖章行的下划线算 R21 的章位、不算 R24 的占位符——真实投标件每处章位都是下划线；待填清单仍会把章位列出来（它是“所有空位”的清单，粒度与 R24 不同：R24 只报必须补的字）。
- 首页对项目点「删除」只会移进回收站：库行、章节、成品、模板全部保留，`/recycle` 页可以恢复或彻底删除；彻底删除/清空才真正清掉 `data/` 下的文件，不可恢复。项目有排队/运行中的任务时删除返回 409；回收站里的项目详情一律 404。`DELETE ?purge=true` 保留给脚本与冒烟。
- 项目附件（「澄清答疑」页）：只收文本型 PDF，单文件 ≤ 60 MB，同一项目内按 sha256 去重（重复上传返回 409 并指回已有记录）；解析后保留每页文本与章节树，扫描件不做 OCR（文本为 0 时提示人工核对）。主招标文件自动登记为 `main` 记录，不能从这里删除。跨文件一致性只比对 8 个可复算字段（截止时间、预算、最高限价、保证金、投标有效期、工期、项目编号、项目名称）：按行识别字段名与取值，遇到「变更为 / 修改为 / 调整为 / 更正为 / 延期至」等变更词取后面的值，带「是否 / 能否 / 可否 / 请问」的提问行跳过；金额归一到元比较，日期同时比时刻；台账缺该字段或附件认不出具体值时判「无法核验」，不算冲突。同一字段在多份附件都出现时合并为一条：结论按 冲突 > 无法核验 > 一致 取最严重的，来源并列展示。附件不参与主流程抽取与写作，冲突只在页面提示，仍需人工按最新文件更新台账。

## 8. 界面截图

以下均为 1440 宽真实页面（业务页使用 S1 演示项目：72 页招标文件，报价 298 万；多用户页面使用演示账号）。

**首页：上传、项目列表、进度横幅，行内可停止任务、移进回收站**

![首页](docs/screenshots/ui-home.png)

**大纲：逐章正文，可直接改段落与表格**

![大纲编辑](docs/screenshots/ui-outline.png)

**段落级 AI 改写：扩写 / 润色 / 缩写 / 重写，先看原文与建议 diff，确认后写回并留版本**

![段落改写](docs/screenshots/ui-rewrite.png)

**企业素材库：文档上传切块、启停、切片详情与检索测试（投标人资料 → 素材库）**

![企业素材库](docs/screenshots/ui-knowledge.png)

**澄清答疑：澄清 / 更正 / 答疑 PDF 独立入库并保留页码，按字段与主文件台账对账（冲突 / 一致 / 无法核验）**

![澄清答疑](docs/screenshots/ui-documents.png)

**附件原文：按页查看解析文本，可上下翻页**

![附件原文](docs/screenshots/ui-documents-page.png)

**一页纸决策单：风险条、截标倒计时、三态统计、评分覆盖、废标红线与暗标摘要，可打印/另存 PDF**

![一页纸决策单](docs/screenshots/ui-decision.png)

**评分点响应矩阵：评分项 → 章节 → 状态 / 关键词覆盖 / 关联规则，支持页码弹原文**

![评分点响应矩阵](docs/screenshots/ui-matrix.png)

**暗标与内部重复自检：作者/页眉/隐藏文字/白色字体/批注修订/重复段落定位，独立于 24 条规则**

![暗标与内部重复自检](docs/screenshots/ui-anonymity.png)

**用量与审计：模型调用次数、token、耗时、按模型/阶段/项目/用户分布，以及带操作人的关键操作日志**

![用量与审计](docs/screenshots/ui-monitor.png)

**首次启动：本地初始化管理员账号，说明三档角色边界（不开放自助注册）**

![首次初始化](docs/screenshots/ui-setup.png)

**登录页：本地账号登录，登录后按角色展示可操作功能**

![登录](docs/screenshots/ui-login.png)

**用户管理（管理员）：新建账号、分配角色、启停/重置密码/删除，账号与项目归属、操作留痕联动**

![用户管理](docs/screenshots/ui-users.png)

**待填清单：占位符逐条定位到章节与段落，「填入已知项」批量回填**

![待填清单](docs/screenshots/ui-placeholders.png)

**导出历史：每次导出留一份带时间戳的成品，标出最新，可删单条或清理旧版**

![导出历史](docs/screenshots/ui-export-history.png)

**回收站：软删的项目仍占磁盘，恢复或彻底删除都由这里决定**

![回收站](docs/screenshots/ui-recycle.png)






