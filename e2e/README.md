# e2e 冒烟

页面级冒烟，跑在真实服务和真实数据库上。默认**只读**，不改任何演示数据；加 `--full` 才会新建一个 `e2e-时间戳.pdf` 项目跑完整流程。

## 前置

```powershell
# 服务在跑（API + worker 都要在，--full 需要 worker）
pwsh deploy/local/start.ps1

# 首次：装 playwright（不下载浏览器，复用本机已装的 Chromium）
cd e2e; npm install

# 若没有默认浏览器，指定已有 Chromium
$env:CHROME_EXE = "$env:LOCALAPPDATA\ms-playwright\chromium-1255\chrome-win64\chrome.exe"

# 登录账号：默认 admin / Zhibiao@2026（空库首次跑会自动初始化这个管理员）
# 如果你在页面里改过管理员密码，请通过环境变量传入
$env:ZHIBIAO_USER = "admin"
$env:ZHIBIAO_PASSWORD = "Zhibiao@2026"
```

## 跑

```powershell
cd e2e
node smoke.mjs                       # 只读冒烟，约 30 秒
node smoke.mjs --bidcheck            # 体检链路：上传仿真标书 → 校验结论与渲染缓存 → 删记录
node smoke.mjs --full                # 全链路，需 ZHIBIAO_PDF 指向一份 PDF
$env:ZHIBIAO_BASE = "http://127.0.0.1:8010"; node smoke.mjs   # 指向别的端口
```

失败时会打印 `FAIL-` 行并以非零码退出，适合挂到 CI 或提交前手工跑。

## 覆盖范围

只读模式（63 项断言）：

- 登录：调用 `/api/auth/status` 与 `/api/auth/login`（空库自动走 `/api/auth/bootstrap` 初始化管理员），把会话 Cookie 注入浏览器，确认「登录会话建立」；
- API：`/health`、项目列表、24 条检查齐全、三态统计自洽、章节非空、台账非空、导出历史接口形状、附件列表与跨文件一致性对账接口形状、自查表接口能出真 docx（PK 魔数）、体检记录接口可用；
- 页面：首页（项目链接、顶栏用户菜单、退出按钮）、用量与审计（审计表「操作人」列、按用户用量区块）、用户管理（管理员可见时校验账号表与新建账号表单）、台账页（表格）、响应矩阵页（4 个统计卡 + 矩阵行）、大纲页（左右分栏、章节目录、默认选中一章、项目导航五项、无下一步按钮）、检查页（四格统计卡、五个子页签、AI 审查面板与手动触发按钮、暗标自检面板 4 卡 / 9 项、位置清单展开后「去这一章」能跳到大纲并自动选中该章）、导出页（导出按钮 / 导出自查表入口 / 导出历史可展开且有删除按钮）、项目总览（6 个 KPI 卡 + AI 参与摘要 4 格 + 澄清对账 4 格 + 台账或空态）、澄清与更正（读标要求子页签：上传区、附件表或空态、跨文件一致性区块、附件原文弹窗）、素材库、投标人资料、回收站（表格或空态）、标书体检页（上传区 + 记录表）；
- 全局：各页无「加载失败/请求失败」提示，无 JS 异常。

`--bidcheck`（额外 20 项，合计 83 项，跑完删记录）：

- 跑之前先删掉该样本的渲染缓存文件（`data/cache/render/<sha256>-<backend>.pdf`，按 sha256 前缀全删），保证“首次渲染 miss”不受手工跑过体检的影响；
- 上传 `demo/fixtures/C_图片章_投标文件.docx`：建记录、19 章、渲染出页数、页码取自页脚、三态自洽、首次渲染 `miss`、带 9 项以上暗标自检结果；
- 红章：`sealed_sections` 恰好 3 章，R21 的结论里写明「已检出印章」；
- 同一份文件再传一次 → `render_cache=hit`（渲染缓存回归）；
- 带 `tender_id` 再传一次 → `linked=true` 且 R03 给出结论；否决条款不再进 R03（「报价唯一性」不出现在必须修/无法核验里），有分值却没写章节的评分项仍判必须修（「产品选型与应急预案」）；
- 记录可回读；三次上传的记录全部 `DELETE` 掉，再访问返回 404。

`--full`（额外 8 项）：

- 上传指定 PDF → 轮询任务到 `done`（最多 20 分钟）→ 24 条检查 → `can_export=true` → 自查表可导出；
- 调 `DELETE /api/tenders/{id}?purge=true` 彻底删掉这个临时项目 → 列表里没有它了 → 回收站里也没有 → 再访问返回 404；
- 全程 `try/finally`：中间任何一步失败（任务 failed、断言不通过）也会把项目彻底删掉。

## 截图

`shot-bidcheck.mjs` 重截「标书体检」页：上传一份 docx → 打开页面截图 → 删掉这条记录，演示库里不留垃圾。

```powershell
node shot-bidcheck.mjs ..\data\exports\<成品>.docx ..\demo\preview\界面_标书体检.png <tender_id>
node shot-bidcheck.mjs ..\demo\fixtures\C_图片章_投标文件.docx ..\demo\preview\界面_标书体检_红章.png
```

`shot-ledger.mjs` 重截「读标台账」页与「评审因素类型」Tab：等页面表格渲染完再截，不影响数据。

```powershell
node shot-ledger.mjs <tender_id> ..\demo\preview\界面_读标台账.png ..\demo\preview\界面_评审因素类型.png
```

## 注意

- 没有账号的数据库首次跑只读模式时，会用 `ZHIBIAO_USER` / `ZHIBIAO_PASSWORD`（默认 `admin / Zhibiao@2026`）创建初始管理员；更推荐先在页面首次启动引导里创建自己的管理员，再通过环境变量把账号密码传给冒烟脚本。
- 若 `ZHIBIAO_USER` 不是管理员，用户管理页检查会自动跳过的（不访问被管理员权限拦截的页面）。
- `--full` 跑完不留项目、不进回收站，可以反复跑。页面上的「删除」是软删进回收站（T34），这里直接用 `purge=true` 绕过回收站，避免残留。
- 只读模式挑的是列表里第一个有页数的项目（演示库按接口顺序 S1 在前，即 72 页那份）；换库后自动选中唯一的项目。
- 若 `--full` 因网络断开等极端情况没删干净，日志会打印 `清理失败，请手工删 <id>`，手工调一次 `DELETE /api/tenders/<id>?purge=true` 即可。
