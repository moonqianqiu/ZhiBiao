# 智标 · Agent 写标工作流

> 适用版本：v0.8.4（2026-12-23 收口）
> 本文说明 `app/agent/` 的当前实现：状态机、子 Agent 分工、上下文工程、自动修复边界与配置项。
> 整体分层与主链路见 [架构设计](架构设计.md)，产品能力见 [根 README](../README.md)。

## 1. 定位与边界

AI 自动化写标把「读标 → 大纲 → 写作 → 规则检查 → 独立审查 → 自动修复 → 复核 → 定稿」做成一个受限工作流：主控在代码状态机里推进，子 Agent 在干净、窄上下文中完成单步任务，循环到通过或必须由人工介入为止，全程可追踪、可恢复、可回滚。

| 模式 | 入口 | 行为 |
|---|---|---|
| `full` 全流程 | 上传时选「全 AI 自动写标」（`mode=auto`），或在总览 / AI 流程页对已有项目启动全流程（已有正文需 `confirm_overwrite` 确认） | 复用或补齐 parse → extract → outline；逐章写作并覆盖 `llm` 章节正文（先留版本快照）；进入检查与审查修复循环 |
| `improve` 审查修复 | 总览 / AI 流程页启动 | 不重写已有章节；从规则检查 → 独立审查 → 自动修复开始，适合手工改过的稿子 |

明确不做：

- 不把流程控制交给自由对话的 LLM：主控是代码状态机，LLM 只做写作、审查、修复等单步判断；
- 不开放任意工具或长期记忆改写：只给审查 / 修复子 Agent 5 个只读工具，最多 3 步；
- 不自动导出：定稿只表示「可以导出」，最终导出由用户在导出页确认；
- 不修改 `quoted`（照录）与 `template`（模板表单）章节正文；
- 不凭空补资质、业绩、人员、报价、法定承诺或法律文本；
- 不绕过 OCR 数据出境确认（缺 OCR 时流程中断，等用户在页面完成）。

## 2. 角色与模块

| 模块 | 位置 | 职责 |
|---|---|---|
| 主控 `WorkflowRunner` | `app/agent/runner.py` | 按阶段执行 preparing / planning / writing / checking / reviewing / fixing / rechecking / finalizing，维护 run 状态、检查点、预算与心跳 |
| 编排决策 | `app/agent/orchestrator.py` | `decide_next_action` 按 finding 台账、进展与预算统一决定下一步：修复 / 询问用户 / 定稿 / 延长轮次 / 暂停；`frozen_section_seqs` 冻结反复修改的章节 |
| 写作子 Agent | `app/agent/write.py` | 逐章（`strategy="llm"`）生成，可有限并发（`agent_write_concurrency=3`），单章失败降级为结构草稿 |
| 独立审查子 Agent | `app/agent/review.py` | 干净上下文复核成稿，输出结构化 findings；按字符预算分批，后续只增量复审被改章节 |
| 修复子 Agent | `app/agent/fix.py` | 消费 finding，产出最小 `patch` 或 `rewrite_section`，由代码校验后落库、留快照、可回滚 |
| 规则 finding | `app/agent/rule_findings.py` | 把确定性规则的 `must_fix` 定位到章节并转为 finding，与审查 finding 共用修复闭环 |
| 只读工具 | `app/agent/tools.py` | `search_facts` / `search_sections` / `read_section` / `get_bidder_profile` / `list_rule_issues` |
| 上下文与存储 | `app/agent/context.py`、`store.py` | 上下文装配、预算裁剪、工作记忆压缩、历史检索；run / task / event / interrupt / finding / attempt / memory 读写 |
| 检查结果 AI 辅助修复 | `app/services/assist_fix.py` | 对规则问题生成修复提案（预览 → 确认应用 → 自动重检 → 可回滚），供 AI 辅助写标项目使用 |

## 3. 状态机与中断

**阶段**：`preparing → planning → writing → checking → reviewing → fixing → rechecking → finalizing`（`improve` 从 `checking` 进入）。run 状态：`queued / running / awaiting_user / awaiting_export / failed / cancelled`。

`checking → reviewing → fixing → rechecking` 是一轮「检查—审查—修复—复核」：下一轮只处理仍 open 的 finding、被改动章节与新引入问题，不做全量重写。

**定稿条件**：无可自动修复项，且无待人工确认的中 / 高风险 finding。全自动模式（`agent_full_auto_defer_residual=true`）对残留项自动记录为「待人工复核」并收束定稿，不阻塞导出；`improve` 模式在缺资料、需要人工拍板或到达上限时暂停等用户处理。

**中断原因（`workflow_interrupts.kind`）**：

| kind | 触发 | 恢复后 |
|---|---|---|
| `ocr_required` | 存在扫描页且未 OCR | 用户完成 OCR 后重新启动 / 继续 |
| `missing_bidder_info` | 缺投标人必填字段或占位项未处理 | 补资料或确认忽略后继续 |
| `bidder_checklist` | 投标人资料核对清单待确认 | 确认后继续 |
| `finding_needs_user` | 中 / 高风险 finding 不可自动修，或单问题达尝试上限 | 手动改、接受不改（填原因）或给指示重试 |
| `rule_blockers` | 确定性检查仍有 `must_fix` 阻断项 | 用户确认忽略后继续，或先处理规则问题 |
| `no_progress` | 连续 `agent_max_no_progress_rounds` 轮无进展（全自动模式改为记录后定稿） | 处理后继续 |
| `max_iterations` | 达到轮次上限仍有 open finding（有实际修复进展时可自动延长，直到硬上限 `agent_hard_max_iterations=12`） | 追加轮次或结束 |
| `budget_exceeded` | token / 墙钟 / 调用次数超限 | 追加预算或停止 |
| `agent_error` | 模型连续不可用，或输出多次 schema 校验失败 | 检查网关后重试 |

**刹车默认值**：轮次 5（硬上限 12）、单 finding 最多 2 次修复、单章最多修 2 轮、连续 2 轮无进展停、单 run 30 万 token / 1800 秒 / 120 次调用、写并发 3。

**幂等与恢复**：`workflow_tasks` 以任务键去重；中断只结束当前执行段（`workflow` job），`workflow_runs` 保持 `awaiting_user / awaiting_export`；恢复时入队新的 `workflow` job 从断点继续。修复落库用 `Section.version` 乐观锁，版本冲突转 `stale` 交编排重排，不覆盖用户手工修改。

## 4. 上下文工程

**四层上下文**

| 层 | 内容 | 进入模型方式 |
|---|---|---|
| L0 权威数据 | 台账、评分项与标准、否决条款、澄清决策、投标人资料、章节正文与版本、规则结果 | 按任务范围切片、按 ID 注入，永不以摘要替代 |
| L1 工作流状态 | 阶段、轮次、计划 / 待办、决策、open finding 统计、预算用量、工作记忆 | 主控读取；子 Agent 只拿与任务相关部分 |
| L2 步骤上下文包 | 任务说明、约束、证据切片、正文摘录、失败尝试、素材检索、输出 schema | 本次调用全部用户上下文，按优先级在预算内拼装 |
| L3 原始轨迹 | 完整 prompt、模型响应、上下文清单、页面、diff | 不进上下文，落 `data/artifacts/<tender_id>/workflow/<run_id>/` 备查 |

**隔离原则**：写作、审查、修复每次都是全新上下文；审查不继承写作过程推理，只拿成稿与权威约束；复审只发被改章节；修复只看目标 finding（同章最多合并 2 条）与相关证据。

**组装顺序与预算**：前部放系统角色、硬约束、输出 schema 与任务目标；中部按优先级放正文 / 评分标准与澄清 / 台账与投标人信息 / 素材引用 / 失败尝试；尾部重申关键约束与输出格式。总预算 `agent_context_budget_tokens=24000`，达到 `agent_compact_trigger_ratio=0.65` 触发裁剪或拆任务；评分标准、否决条款、澄清决策、台账事实与 finding ID 属保护内容，超预算时拆任务而不是裁掉。

**工作记忆**：结构化 JSON 存在 `workflow_runs.state["working_memory"]`（目标、阶段、计划、决策、open finding 计数与 top 项、最近动作、失败尝试、下一步），每轮由 `context.compact_working_memory` 合并更新，上限 `agent_working_memory_max_tokens=1200`；结构化事实直接读表，不依赖摘要。

**历史检索**：`context.search_history` 先按 `run_id / section_id / finding_id / kind` 做结构化过滤，再对 `agent_memory_entries.summary_text` 与 `content` 做 `ILIKE` 关键词匹配，返回卡片摘要；不引入向量库，也没有 pg_trgm 专用索引。原始轨迹只归档，不删除。

**素材与防编造**：写作按章节检索企业素材 top-k（默认 4）并保留引用；模型输出须通过 schema 校验。

## 5. 自动修复边界

**允许自动修复（同时满足）**：

- 章节 `strategy == "llm"`（`quoted / template / placeholder` 不建修复任务）；
- 严重度为 `high` 或 `medium`（`low` 直接 `wont_fix`，避免主观小问题反复耗轮次）；
- 类别 / 摘录 / 问题 / 建议不含事实类禁用词（资质、证书、业绩、人员、项目经理、团队、报价、金额、价格、财务、资产、承诺、法定、签章、盖章、签字、授权、声明、营业执照、信用、社保、纳税、有效期、证书编号、合同金额 等）；
- 例外：属于「台账一致性 / 前后一致」且是删改已写错的事实（并非新增或补充事实，如未记载的证书、张冠李戴）时允许自动修正。

**必须人工（`needs_user`）**：需要新增或猜测事实的内容、法定承诺与声明、报价、澄清冲突未拍板、证据不足的 finding、超过单问题尝试上限、`quoted / template` 章节的问题。

**补丁校验（落库前，代码侧）**：`patch` 最多 3 个且 `old_text` 在当前章节恰好出现 1 次；`rewrite_section` 有篇幅上限；校验禁用词与证据中不存在的新数值样式；版本乐观锁冲突 → `stale`；通过后写 `agent_fix_attempts`、章节快照（source=`agent_fix`）、`gen.json` 并重算 24 条规则，finding 进入 `fixed_candidate` 等待增量复审。

**回滚**：每次修复尝试可在 UI 逐条「回滚」，调用 `pipeline.restore_revision` 恢复正文，finding 回到 `open` 并记事件。

**规则 finding**：`sync_rule_findings` 把规则 `must_fix` 对应到章节并建 `source=rule` 的 finding（指纹 `rule:<rule_id>`）；定稿复核确认规则已 `pass` 后由 `resolve_passed_rule_findings` 回写 `verified`。

**finding 状态**：`open / fixing / fixed_candidate / verified / needs_user / wont_fix / accepted / rolled_back / stale`。

## 6. 数据模型（迁移 `a9f3c1d7e5b2`）

| 表 | 用途 |
|---|---|
| `workflow_runs` | 一次运行的 mode / status / phase / iteration / state(JSONB) / budget / usage / summary / pause_reason / paused_at；同一项目只允许一个活动 run（部分唯一索引） |
| `workflow_tasks` | 子任务（prepare / write_section / review_batch / fix_finding 等）的输入摘要、结果、用量、状态与幂等任务键 |
| `workflow_events` | 同一 run 内 `seq` 单调递增的事件流，供前端增量拉取与排查 |
| `workflow_interrupts` | 中断项：kind、说明、payload、options、status、response |
| `agent_findings` | finding 台账：指纹去重、严重度、类别、摘录、建议、auto_fixable、status、attempts、max_attempts、所属轮次 |
| `agent_fix_attempts` | 每次修复的前后版本、before 快照引用、diff、证据、状态与原因 |
| `agent_memory_entries` | 压缩后的摘要 / 决策 / 失败笔记，供历史检索 |

同步字段：`tenders.meta["workflow"]` 存活动 run 摘要；`tenders.meta["ai_review"]` 在运行结束同步最终审查结果，兼容总览与检查页；`jobs.kind="workflow"`；`runs.stage` 记 `workflow:*` 用量。

## 7. API 与前端

**接口（`/api/workflow`，均按 `can_access_tender` 校验项目归属）**

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/workflow?tender_id=` | 当前 / 最近运行摘要 |
| POST | `/api/workflow/runs` | 启动 run（mode=full/improve；已有正文的全流程需确认覆盖，否则 409 `overwrite_confirm`） |
| GET | `/api/workflow/runs/{run_id}` | run 详情 |
| GET | `/api/workflow/runs/{run_id}/events?after_seq=` | 增量事件 |
| GET | `/api/workflow/runs/{run_id}/findings` | finding 台账 |
| GET | `/api/workflow/findings/{id}/attempts` | 修复尝试与 diff |
| GET | `/api/workflow/runs/{run_id}/history/search` | 记忆摘要检索 |
| POST | `/api/workflow/runs/{run_id}/resume` | 处理中断并继续 |
| POST | `/api/workflow/runs/{run_id}/cancel` | 取消 |
| POST | `/api/workflow/findings/{id}/accept` | 接受不改（填原因） |
| POST | `/api/workflow/findings/{id}/retry` | 带补充指示重试修复 |
| POST | `/api/workflow/fix-attempts/{id}/rollback` | 回滚一次修复 |
| POST / GET | `/api/tenders/{id}/assist-fix/proposals`、`.../proposals/{pid}/apply` | 规则问题的 AI 修复提案（辅助写标用） |

**前端**：项目导航第 6 项「AI 流程」（`frontend/src/pages/Workflow.tsx`），总览与流程页提供启动、阶段时间线、章节写作网格、finding 台账与 diff / 回滚、待介入面板、事件流与历史运行；运行中以 1.5 秒轮询 `GET /api/workflow` 刷新，未实现独立 SSE 端点。

## 8. 配置默认值（`app/config.py`）

| 配置 | 默认 | 说明 |
|---|---|---|
| `agent_workflow_enabled` | `true` | 工作流总开关 |
| `agent_max_iterations` / `agent_iteration_step` / `agent_hard_max_iterations` | 5 / 1 / 12 | 默认轮次、每次追加步长、硬上限 |
| `agent_max_fix_attempts_per_finding` | 2 | 单问题最多尝试次数 |
| `agent_max_section_fix_rounds` | 2 | 单章最多修复轮数，超出冻结 |
| `agent_max_tool_steps` | 3 | 审查 / 修复子 Agent 可调用只读工具步数 |
| `agent_max_no_progress_rounds` | 2 | 连续无进展轮数阈值 |
| `agent_max_tokens_per_run` / `agent_max_wall_seconds` / `agent_max_llm_calls_per_run` | 300000 / 1800 / 120 | 单 run 预算 |
| `agent_full_auto_defer_residual` | `true` | 全自动模式残留项转待人工复核并定稿 |
| `agent_context_budget_tokens` / `agent_compact_trigger_ratio` | 24000 / 0.65 | 单次上下文预算与压缩触发比例 |
| `agent_working_memory_max_tokens` | 1200 | 工作记忆上限 |
| `agent_knowledge_top_k` / `agent_write_concurrency` | 4 / 3 | 每章素材条数 / 写作并发 |
| `review_model` / `review_batch_chars` / `review_max_findings_per_batch` / `review_max_findings_total` | 空（沿用 `LLM_MODEL`） / 9000 / 6 / 18 | 独立审查模型与批次上限 |
| `review_max_tokens` / `agent_fix_max_tokens` | 8192 / 8192 | 审查与修复输出上限 |

## 9. 与首版设计稿的落地差异

首版 898 行设计稿（原稿见 git `d7e9634:docs/plans/2026-12-20-Agent自动写标工作流与上下文工程设计.md`）的主体均已落地，当前实现与草案的主要差异：

- 主控从「按阶段固定调用」收敛为 `orchestrator.decide_next_action` 统一调度；有实际修复进展时可自动延长轮次（默认上限 5，硬上限 12）；全自动模式对残留项自动转待人工复核并定稿。
- 每章最多修 2 轮（`frozen_section_seqs`），避免来回振荡。
- 独立审查与修复子 Agent 可在 3 步内调用只读工具（台账、章节、规则问题、投标人资料）核对后再输出。
- 确定性规则的 `must_fix` 也进入 finding 台账与自动修复闭环。
- 没有独立 SSE 端点，流程页以 1.5 秒轮询增量刷新。
- 历史检索只用结构化过滤 + `ILIKE` 关键词，未建 pg_trgm 索引、未接向量重排。
- 修复策略增加了「删改已写错事实」的台账一致性例外；`low` 级 finding 直接 `wont_fix`。