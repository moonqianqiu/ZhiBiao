# 更新日志（Changelog）

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/)，主要更新记录于此文件。

## [Unreleased]

## [0.6.2] - 2026-12-20

### 重构

- **前端请求层与公共工具**：`api.ts` 抽出统一的查询串与请求助手，去掉重复 fetch 样板；`fmtPages` 收敛到 `format.ts` 并删除三处本地实现；新增 `slotKey`，统一回填建议与占位符工作台的定位键。
- **后端长函数拆分**：`decision.py` 的决策单组装拆为取数、摘要、风险、评审、冲突等独立 helper；`fix.py` 的修复子任务拆出模型调用、重写评估、补丁落库与拒绝记录；`anonymity.py` 的暗标扫描拆出批注读取与各检查项构造。
- **路由与写作阶段去重**：新增 `app/api/deps.py` 合并项目查询与权限校验；`runner.py` 写作阶段合并重复调用参数、blocks 序列化与任务更新分支。

### 清理

- 移除无引用的 `GenerateResult.has_failed`、`ParsedTender.section_titles`、`RegenerateOut`、`ParsedDocument` 与 `iter_sentences`；整理相关 imports。行为保持不变。

## [0.6.1] - 2026-12-20

### 变更

- **首页与标书生成拆分**：顶部导航「标书体检」改为「标书生成」`/generate`。首页不再承载招标文件上传与写标项目列表，只保留欢迎语、项目概览（全部项目 / 编标中 / 已就绪）、功能入口卡片（标书生成、标书体检、投标人资料、用量与审计）和最近项目。
- **标书生成独立页**：`/generate` 集中承载招标文件上传（AI 辅助写标 / 全 AI 自动写标）、处理进度、写标项目列表（进度、停止、进入、删除）与「招标文件生成 / 已有标书体检」两个子页签；原「标书体检」并入「已有标书体检」子页签（`/generate?tab=bidcheck`），旧路径 `/bidcheck` 自动跳转，并说明其用途是复核已有 `.docx` 标书。
- **前端新增**：`pages/Generate.tsx`、首页重写与 `pages/BidCheck.tsx` 支持 `embedded` 嵌入模式，配套首页与标书生成页样式。

### 新增

- **用量与审计清理**：`DELETE /api/usage`（可选 `tender_id`）清空用量调用记录，`DELETE /api/audit`（支持动作、项目、结果、日期筛选，无筛选清空全部）清理审计日志；清理后分别追加 `usage.clear` / `audit.clear` 审计留痕，只读角色返回 403。用量看板与审计日志标题右侧增加「清空用量」「清空审计日志 / 清理当前筛选」按钮，带二次确认与结果提示。
- 新增 `test_clear_usage_and_audit_api` 覆盖只读角色拦截、按动作筛选清理与留痕、按项目清理用量及留痕。

## [0.6.0] - 2026-12-20

### 新增

- **AI 自动化写标工作流**：新增 `app/agent/` 与第 6 项导航「AI 流程」。导入时可选择「AI 辅助写标」或「全 AI 自动写标」，项目总览提供「全 AI 自动写标」「AI 一键处理剩余问题」入口；主控状态机 `WorkflowRunner` 串联 准备 → 规划 → 并行写作 → 规则检查 → 独立审查 → 自动修复 → 复核 → 定稿，`improve` 模式保留已有正文只走检查/审查/修复。
- **审查 finding 台账与自动修复**：独立审查输出升级为可追踪 finding（指纹去重、跨轮重开/验证）；仅 `llm` 章节的中/高风险且不涉及资质、证书、业绩、人员、报价、承诺、签章等事实类内容的 finding 允许自动修复。修复子 Agent 产出 `patch`/`rewrite_section` 最小改动，校验禁用词、证据中不存在的新数值、长度与旧文本唯一性后落库、留快照并重算检查；每次修复保留 diff，可逐条回滚，finding 回到待处理。
- **人工中断与恢复**：遇到需人工确认的问题、规则 blocker、缺投标人信息、OCR、达到最大轮次、无进展或预算超限时暂停并保存检查点，前端按中断类型展示处理项；支持接受不改、重试修复、追加轮次或取消，恢复后从断点继续。
- **上下文工程**：写作/审查/修复子 Agent 各自使用干净上下文，只拿相关台账、章节与 finding；每轮压缩 `working_memory` 保存目标、决策、失败尝试与近期动作，历史检索接口 `GET /api/workflow/runs/{id}/history/search` 从记忆条目按章节/finding/关键词找回内容；单 run 配置 token、调用次数、墙钟时间与迭代预算。
- **AI 流程接口与前端页面**：`/api/workflow` 总览、启动/取消/恢复、事件流、finding 台账、历史检索、接受不改、重试修复与回滚修复；新增 `pages/Workflow.tsx` 展示阶段时间线、章节写作任务、修复子任务、finding 与 diff、上下文预算/工作记忆、事件流；上传接口支持 `mode=auto|assist`。
- **工作流存储**：新增 `workflow_runs` / `workflow_tasks` / `workflow_events` / `workflow_interrupts` / `agent_findings` / `agent_fix_attempts` / `agent_memory_entries` 七张表（迁移 `a9f3c1d7e5b2`）。
- **投标人资料扩展**：`bidder_profiles` 新增 11 个声明函/产品字段（从业人员、营业收入、资产总额、所属行业、产品名称/型号/生产厂/厂址、成本占比、关键组件/工序等）与 `stamps` JSONB；迁移 `c7e4b2a9d1f3`。
- **盖章/签字模板**：`POST /api/bidder/stamps`（PNG/JPG，≤5MB，按 kind 覆盖旧图）、`DELETE /api/bidder/stamps/{id}`、`GET /api/bidder/stamps/{id}/image`；支持企业公章、法定代表人章、授权代表签字三类，默认高度分别为 2.4 / 1.6 / 1.4 cm，图片存 `data/bidder/stamps/`。投标人资料页新增第五个「盖章模板」页签，支持上传/替换/移除与预览。
- **导出自动落章**：导出 docx 时按落款行自动追加对应模板图片（“投标人（盖章）”→企业公章、“法定代表人（签字或签章）”→法人章、“法定代表人或授权代表（签字）”→授权代表签字）；只匹配“标签（盖章/签字）：值”形式的落款行，正文中提及签字/盖章不会误加图片。
- **真实数据表注入**：报价章、业绩章、人员章导出时分别注入报价明细表、类似项目业绩表、拟投入人员表，过滤旧模板生成的重复“项目 | 内容”汇总表；报价数据取自 `tender.meta.quote`，业绩/人员取自投标人资料页素材。
- **招标文件台账新增 `duration`**：从“服务期/工期/履行期限”等原文抽取，供报价/服务方案章节回填。
- **章节写作并行子任务**：模型章节（`llm` 策略）默认 3 路并发写作，共享同一份只读台账；`GENERATION_CONCURRENCY=1` 可退回串行。`LLMClient` 按线程隔离客户端，`UsageRecorder` 加锁累计计数；结果按 `seq` 顺序落库、进度回调线程安全；单章异常降级为该章结构草稿并写 warning，不中断整本；流水线报告标注「逐章写作（N 路并行）」。
- **独立审查子 Agent**：新增 `app/review/`（独立 prompt 与 `reviewer.run_review`），用与写作分开的上下文和独立模型调用复核成稿，只输出严格 JSON 建议（严重度 `high/medium/low`、类别、`section_seq`、引用、问题与建议），不改正文、不占 24 条规则编号、不参与导出闸门。按字符预算（`REVIEW_BATCH_CHARS`，默认 9000）分批，单批/总计条数上限可配（`REVIEW_MAX_FINDINGS_PER_BATCH=6`、`REVIEW_MAX_FINDINGS_TOTAL=18`），可用 `REVIEW_MODEL` 覆盖审查模型；结果写入 `tender.meta.ai_review` 与 `data/artifacts/<id>/review.json`。
- **独立审查接口与后台任务**：`POST /api/tenders/{id}/review` 入队 `review` 任务（有活跃任务时返回 409，写审计 `review.request`），`GET /api/tenders/{id}/review` 返回最近一次结果；worker 新增 `review` 分支。
- **检查页「AI 审查」子页签**：检查页子页签扩为六个，支持手动开始/重新审查、任务进度条、按严重度筛选展示、引用与建议、「去这一章」跳转大纲对应章节；正文修改后自动提示结果已过期。

### 变更

- **项目导航新增「AI 流程」**：项目页步骤条扩为「项目总览 / 读标要求 / 大纲与正文 / AI 流程 / 检查 / 导出」六项；`TenderOut` 增加 `workflow` 摘要，总览展示当前/上次流程状态与 finding 统计。
- **worker 与用量**：新增 `workflow` 后台任务类型，长任务期间心跳保活；`RunUsage` 同时记录 `runs` 表与 `workflow_runs.usage`。
- **项目信息架构重组**：项目导航改为「项目总览 / 读标要求 / 大纲与正文 / 检查 / 导出」五项并去掉步骤编号与「下一步」按钮；原「一页纸决策单」更名 **项目总览** 并放到项目首页（`/tenders/:id` 与旧 `/decision` 重定向到 `/overview`）；「检查与导出」拆成检查页（5 个子页签）与独立导出页（`/export`）；「澄清答疑」更名为「澄清与更正」并收进读标要求子页签（旧 `/documents` 重定向到 `/facts?tab=documents`）。
- **总览新增 AI 参与摘要与澄清对账卡**：决策单接口新增 `ai`（章节总数、模型写作章节、模板/照录/占位章节、素材引用、独立审查状态与严重度）与 `clarifications`（附件数、冲突/一致/无法核验、冲突明细），冲突同时进入风险条；前端总览用四格摘要和冲突卡展示，并链接到 AI 审查与澄清对账。
- **占位符识别增强**：支持无下划线日期模板（`日期：年月日`）、中文括号示例值（如 `（项目名称）`、`（企业名称）`、`（产品名称1）`）、行尾空标签（`单位名称（盖章）：`）；空位记录新增稳定 `offset`，替换时保留标签/日期前缀，批量回填与单个回填均优先按 `offset` 定位，过期位置要求刷新清单。
- **回填角色匹配修正**：`match_field_at` 结合占位符前后文区分“本人系法定代表人”与“明确授权/现委托……代理人”；合并落款“法定代表人或授权代表（签字）”归到授权代表，不再被误判为法定代表人。
- **导出排版修复**：封面投标人不再空白；有标题但无正文的空容器章不再导出；照录章节签名/日期/附件/说明行独立成段，普通章节保留块级段落边界；`_is_title_line` 仅在长度接近标题时过滤，正文引用《投标人资格声明书》不再被误删；附录待填统计与待填清单共用同一套识别；导出任务进度按 5/15/35/65/78/92/96 分段更新。
- **导出耗时与渲染后端**：修复 `word_to_pdf.ps1` 未通过参数传入 `-Docx/-Pdf` 的问题；LibreOffice 改用持久 `data/render_cache/lo_profile` 并串行化，热转换约 20–40 秒；演示机 `.env` 显式 `RENDER_BACKEND=libreoffice`；`.env.example` 补充 `LIBREOFFICE_TIMEOUT_SECONDS` 与说明。
- **模板生成策略**：资格/证明/普通表单改为“标签：值”条目化段落，不再生成重复汇总表；业绩/人员章由导出注入真实材料表；封面章只保留提示（导出时过滤空容器）；仅声明/授权/承诺/函/表/协议/书等章节生成签名行。
- `_refresh_checks` 在正文发生变更时把 `tender.meta.ai_review` 标记为 `stale` 并写明原因。
- 新增导出、占位符、回填角色与盖章 API 回归测试；`tests/unit/export`、`generation`、`rules`、`test_placeholders`、`test_fill`、`test_stamps` 通过；此前并行写作与独立审查新增 7 条单测（全本地伪造 LLM 不联网）。

### 数据库迁移

- `c7e4b2a9d1f3`：`bidder_profiles` 新增声明函/产品字段与 `stamps` JSONB。
- `a9f3c1d7e5b2`：新增 `workflow_runs`、`workflow_tasks`、`workflow_events`、`workflow_interrupts`、`agent_findings`、`agent_fix_attempts`、`agent_memory_entries` 七张工作流/Agent 表。

### 测试

- 新增 `tests/unit/agent/test_workflow_core.py` 8 条本地测试（不联网）：上下文预算与工作记忆压缩、finding 指纹、自动修复策略、补丁校验、工作流存储与 finding 计数、按项目归属的接口权限，以及 mock LLM 的 `improve` 闭环（审查 → 修复 → 复核验证 → 回滚）。
- 修复 `WorkflowRunner` 初始化 `RunUsage` 时缺少 `tender_id` 导致流程入口直接报错的问题。

## [0.5.1] - 2026-12-19

### 新增

- **扫描件 OCR 按需接入**：新增 `app/services/ocr.py`，逐页检测无文本层页（文本层 < 20 字/页）；项目页头、澄清答疑附件与素材库列表在检测到扫描页时显示“扫描件 N 页”标记与手动「OCR 识别」按钮，二次确认后只把扫描页图片发往已配置的第三方 OCR（默认硅基流动 `PaddleOCR-VL-1.5`，prompt 固定为 `OCR:`，清洗 `<|LOC_x|>` 内部标记）。
- **主招标文件 OCR 任务**：`GET /api/tenders/{id}/ocr` 查扫描页与 OCR 状态，`POST /api/tenders/{id}/ocr` 入队 `ocr` 任务；逐页渲染后并发调用第三方 OCR（默认 4 路并发、单页超时 180 秒、单次最多 40 页），结果写入 `data/uploads/{id}.ocr.json` 缓存并记为 `tender.meta.ocr`（页码 / 模型 / 空页 / 失败页 / 截断数 / 耗时）；完成后自动重跑整本（抽取 → 大纲 → 生成 → 自查），`parse` 阶段只把 OCR 文本合并回无文本层的页，重跑不丢。
- **附件与素材库 OCR**：`POST /api/tenders/{id}/documents/{doc_id}/ocr` 写回 `document_pages` 与字数，随即可重算跨文件对账；素材库扫描件 PDF 可先占位入库（0 切片），`POST /api/knowledge/{doc_id}/ocr` 后按 OCR 文本 + 原文重建切片（已有向量需重新生成）；`GET /api/ocr/capabilities` 返回 OCR 可用性、出境主机、页数上限与模型。
- **数据出境双闸门与降级**：延续 `AI_ALLOW_TEXT_EGRESS` 部署级开关，接口层再要求请求显式 `allow_ai_egress=true`，未确认 / 不可用返回 4xx 并说明原因；不新增本地 OCR 依赖，未配置时保留“疑似扫描件、人工核对”的原提示。OCR 结果只标“来自 OCR”与页码 / 模型信息，不编置信度、不做印章判断、不承诺复杂表格精度。
- **前端**：项目页头 OCR 提示条（待识别页 / 进度 / 完成摘要 / 失败提示）、澄清答疑附件行内标记与 OCR 按钮、素材库行内“扫描件 / OCR”标记与 OCR 按钮；首页上传提示同步更新。

### 变更

- 纯扫描件（无文本层且尚未 OCR）首次上传时，全量任务在解析完成即停下（状态“已解析”），不再对着空文本调用模型抽取 / 生成；页面提示按扫描页手动 OCR，OCR 完成后再整本重跑。
- `.env.example` 增加 `OCR_PAGE_MIN_CHARS` / `OCR_RENDER_DPI` / `OCR_TIMEOUT_SECONDS` / `OCR_CONCURRENCY`，`OCR_MAX_PAGES` 默认值 8 → 40（实测单页约 75~90 秒，60 秒超时会大面积失败）。
- 新增单测 14 条（全 mock 不联网：检测阈值、`OCR:` prompt、失败 / 空页处理、并发与顺序、闸门、缓存合并、parse 合并、主文件任务、纯扫描件跳过模型、附件与素材库 OCR），后端单测合计 317 条。

### 数据库迁移

- 无新迁移（复用 `tenders.meta` / `tender_documents.meta` / `knowledge_documents.meta` 与 OCR 文本缓存文件）。

## [0.5.0] - 2026-12-19

### 新增

- **项目附件与澄清答疑**：新增 `tender_documents` / `document_pages` / `document_sections` 表；澄清 / 更正、答疑、附件说明 PDF 独立入库（单文件 ≤ 60 MB，同一项目内按 sha256 去重），解析后保留每页文本与章节树；主招标文件自动登记为 `main` 记录且不可删除。
- **跨文件一致性对账**：把附件里的字段取值与主招标文件台账逐条比对，输出 `conflict` / `consistent` / `unverifiable` 三态清单：识别「变更为 / 修改为 / 调整为 / 更正为 / 延期至」等变更表述并取其后的值，跳过「是否 / 能否」提问行；支持截止时间、预算、最高限价、保证金、投标有效期、工期、项目编号、项目名称 8 个字段；同一字段在多份附件都出现时按字段合并成一条（冲突 > 无法核验 > 一致，来源并列）。
- **接口**：`GET /api/tenders/{id}/documents`、`POST /api/tenders/{id}/documents`（multipart 上传）、`DELETE /api/tenders/{id}/documents/{doc_id}`、`GET /api/tenders/{id}/documents/{doc_id}/pages/{page_no}`、`GET /api/tenders/{id}/clarify-consistency`；上传 / 删除写入审计日志。
- **前端**：项目页新增「澄清答疑」标签页（上传区、附件表、对账三态统计与明细、冲突提示条、附件原文按页弹窗），首页项目行新增「附件」入口。
- 新增 `tools/make_demo_clarifications.py` 与 `demo/clarifications/` 两份演示 PDF（澄清通知第 1 号、答疑纪要第 1 号）。

### 变更

- 版本号升至 `0.5.0`。
- 主招标文件登记记录自动回填正文字数（汇总解析阶段的 `pages` 表，不重新解析 PDF；历史空值会在打开附件页时补齐）。
- 页面冒烟新增附件列表、跨文件一致性接口与「澄清答疑」页断言（含原文弹窗），只读 59 项、体检链路 79 项；后端单测新增 9 条附件与对账测试（共 303 条）。
- 补充「澄清答疑」与「附件原文」两张界面截图；README 更新链路、目录、进展（T54）与已知限制。

### 数据库迁移

- `b4d9e2c7a108`：新增 `tender_documents`、`document_pages`、`document_sections` 表及唯一约束 `uq_tender_documents_sha`、`uq_document_pages_doc_page`。

## [0.4.0] - 2026-12-18

### 新增

- **本地多用户与三档角色**：新增 `users` / `user_sessions` 表与 `tenders.owner_id` 项目归属；固定 `admin`（管理员）/ `editor`（编辑者）/ `viewer`（只读访客）三档角色。首次启动在页面引导创建管理员，或用命令 `python -m app.cli user create` 初始化；不开放自助注册。
- **登录与会话**：密码使用 PBKDF2-SHA256 哈希；登录后签发 httpOnly + SameSite=Lax 的本地会话 Cookie，服务端只存 token 的 SHA-256，默认 7 天过期（`SESSION_TTL_HOURS` 可配）；登出、改密、停用或删除账号后旧会话立即失效。
- **权限边界**：管理员管理账号与查看全部项目；编辑者创建并编辑自己的项目（兼容历史未归属项目），不能访问其他编辑者的项目；只读访客可查看与下载，不能执行写入操作。未登录访问受保护接口返回 401。
- **前端**：新增首次初始化页、登录页、顶栏登录用户菜单（显示用户名与角色、点击用户名修改本人密码、退出登录），管理员专属「用户管理」页面支持新建账号、修改显示名/角色、启停、重置密码与删除；接口 401 自动回到登录页。
- **审计与用量**：认证与用户管理动作写入审计日志；业务操作自动记录实际登录人（`actor_id` + 显示名），审计表新增操作人列；用量看板新增「按用户用量」，按项目归属聚合 token 与调用次数。

### 变更

- 版本号升至 `0.4.0`。
- 任务 worker 执行项目任务时按项目归属注入操作人；项目列表、回收站、任务与体检对照接口同步校验项目归属。
- 页面级冒烟新增登录会话、用户菜单、按用户用量、操作人列与用户管理页断言，只读 52 项、体检链路合计 72 项；后端单测新增 8 条多用户测试（共 294 条）。
- 补充首次初始化、登录与用户管理三张界面截图，并更新首页与用量审计截图。

### 数据库迁移

- `e3a8c6d41b27`：新增 `users`、`user_sessions` 表与 `tenders.owner_id` 字段及索引。

## [0.3.0] - 2026-12-18

### 新增

- **暗标元数据与内部重复自检**：独立检查包（不占 24 条规则编号），扫描作者/最后修改人/单位属性、正文与页眉页脚公司名或图片 Logo、隐藏文字、白色字体、批注、修订痕迹，以及同文档重复/高相似段落；提交生成的 docx 自动清空作者等核心属性；检查页与标书体检页均可查看定位。
- **评分点响应矩阵**：读标台账新增「响应矩阵」标签页，将 `kind=score` 评分项串联到对应章节，展示响应状态、关键词覆盖率、关联 R03 / R10–R12 规则与原文页码，支持按未响应项筛选。
- **一页纸决策单与原文跳页**：新增可打印/另存 PDF 的决策单页面，汇总风险条、截标倒计时、三态统计、评分覆盖、废标红线、关键台账与暗标摘要；检查、台账、矩阵与决策单的页码可弹出原文摘录高亮，并可打开招标 PDF 对应页。
- 新增 `app/services/anonymity.py`、`matrix.py`、`decision.py`，新增原文页与 PDF 接口；补充对应单元测试与三张界面截图。

### 变更

- 版本号升至 `0.3.0`。
- 导出 docx 自动清空作者、最后修改人等核心属性，降低暗标场景泄露身份信息的风险。
- 页面级冒烟扩充至只读 43 项、体检链路 63 项，覆盖暗标面板、响应矩阵与一页纸决策单。

## [0.2.0] - 2026-12-18

### 新增

- **审计日志与用量看板**：关键操作写入审计日志，支持按动作、项目、结果与时间筛选；新增 `/monitor` 页面，展示调用次数、token 消耗、耗时及按天 / 模型 / 阶段 / 项目分布。
- **企业素材库（RAG）**：支持 PDF / DOCX / TXT / MD 上传入库、切块并保留标题与页码；默认本地关键词检索，可选 `bge-m3` 语义检索；技术标写作和段落改写自动检索并记录引用来源。
- **段落级 AI 改写**：针对单个段落进行扩写、润色、缩写或重写，支持目标字数、补充要求和素材引用；生成结果提供 diff 预览，确认后写回并记入版本历史，同时重算合规检查。
- **演示素材与文档**：新增 `demo/knowledge/` 演示素材与导入脚本；补充素材库、用量审计和段落改写的界面截图及使用说明。

### 变更

- 版本号升至 `0.2.0`。
- 素材库入口整合在「投标人资料」页的「素材库」标签页，与结构化投标人资料互补。
- 知识库解析明确提示：扫描件 PDF 暂不做 OCR，无法提取文本时会给出说明。
- 段落改写任务纳入后台任务队列，支持进度推送与阶段状态展示。

### 修复

- 修复任务 SSE 推送未携带 `payload`，导致段落改写进度页面无法获知 `rewrite_id` 的问题。
- 修复素材引用写入 JSONB 时 `document_id` 为 UUID 导致序列化失败的问题。

### 数据库迁移

- `b8d5f3a12c04`：新增审计日志表及 `runs.created_at` 索引。
- `c1f6a9d40e15`：新增知识库文档、知识库切片表及章节引用字段。
- `d2e7b5c31f06`：新增段落改写建议表。

## [0.1.0] - 2026-12-18

首个可用版本。

### 新增

- **读标与台账**：解析招标 PDF 并切分章节，抽取项目台账、评审因素（评分 / 否决 / 规则）和格式清单；支持招标文件内部矛盾自检。
- **标书生成与编辑**：按否决条款搭建大纲并逐章生成；支持章节段落与表格编辑、版本历史、单章重跑、报价与技术参数对照。
- **可视化待填工作台**：支持独立空位、日期模板和多段文本；投标人资料扩充至 24 个字段，支持业绩 / 人员素材、自动回填覆盖率预览与选定项回填。
- **24 条合规规则**：三态检查（通过 / 必须修复 / 无法核验），每条结论可回溯原文页码与规则依据；支持离线评测与问题定位到章节。
- **既有标书体检**：上传已完成的 `.docx`，可对照招标文件运行同一套规则，渲染 PDF 后定位结论页码。
- **导出与交付**：生成 docx（封面、目录页码、页眉页脚、表格还原），提供自查表导出、导出历史管理、公司模板样式继承与页码证据校验。
- **任务与运维**：后台任务队列、进度推送、任务取消 / 停止、运行记录与回收站；审计前的基础用量计量；云端 CI 与页面级冒烟测试。

[Unreleased]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.6.2...main
[0.6.2]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.6.1...v0.6.2
[0.6.1]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/moonqianqiu/ZhiBiao/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/moonqianqiu/ZhiBiao/releases/tag/v0.1.0