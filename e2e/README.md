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

只读模式（35 项断言）：

- API：`/health`、项目列表、24 条检查齐全、三态统计自洽、章节非空、台账非空、导出历史接口形状、自查表接口能出真 docx（PK 魔数）、体检记录接口可用；
- 页面：首页（项目链接）、台账页（表格）、大纲页、检查页（四格统计卡、导出按钮、导出自查表入口、导出历史可展开且有删除按钮、位置清单展开后「去这一章」能跳到大纲并自动展开该章）、素材库、投标人资料、回收站（表格或空态）、标书体检页（上传区 + 记录表）；
- 全局：各页无「加载失败/请求失败」提示，无 JS 异常。

`--bidcheck`（额外 19 项，跑完删记录）：

- 跑之前先删掉该样本的渲染缓存文件（`data/cache/render/<sha256>.pdf`），保证“首次渲染 miss”不受手工跑过体检的影响；
- 上传 `demo/fixtures/C_图片章_投标文件.docx`：建记录、19 章、渲染出页数、页码取自页脚、三态自洽、首次渲染 `miss`；
- 红章：`sealed_sections` 恰好 3 章，R21 的结论里写明「已检出印章」；
- 同一份文件再传一次 → `render_cache=hit`（渲染缓存回归）；
- 带 `tender_id` 再传一次 → `linked=true` 且 R03 给出结论；没抽到分值的「报价唯一性」不再判必须修，而是无法核验并写明“没抽到该项分值”；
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

## 注意

- `--full` 跑完不留项目、不进回收站，可以反复跑。页面上的「删除」是软删进回收站（T34），这里直接用 `purge=true` 绕过回收站，避免残留。
- 只读模式挑的项目是"页数最多的第一个"，所以演示库有 S1/S2 时测的是 210 页那份；换库后自动选中唯一的项目。
- 若 `--full` 因网络断开等极端情况没删干净，日志会打印 `清理失败，请手工删 <id>`，手工调一次 `DELETE /api/tenders/<id>?purge=true` 即可。
