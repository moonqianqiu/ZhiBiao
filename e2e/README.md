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
node smoke.mjs --full                # 全链路，需 ZHIBIAO_PDF 指向一份 PDF
$env:ZHIBIAO_BASE = "http://127.0.0.1:8010"; node smoke.mjs   # 指向别的端口
```

失败时会打印 `FAIL-` 行并以非零码退出，适合挂到 CI 或提交前手工跑。

## 覆盖范围

只读模式（24 项断言）：

- API：`/health`、项目列表、24 条检查齐全、三态统计自洽、章节非空、台账非空、导出历史接口形状；
- 页面：首页（项目链接）、台账页（表格）、大纲页、检查页（四格统计卡、导出按钮、导出历史可展开且有删除按钮）、素材库、投标人资料；
- 全局：各页无「加载失败/请求失败」提示，无 JS 异常。

`--full`（额外 4 项）：

- 上传指定 PDF → 轮询任务到 `done`（最多 20 分钟）→ 24 条检查 → `can_export=true`。

## 注意

- `--full` 会留下一个 `e2e-*.pdf` 项目（当前没有删除项目的端点），验收后可以手工清掉：停服务，直接删 `data/uploads` 下对应 PDF 与库里的行，或等后续加 `DELETE /api/tenders/{id}`。
- 只读模式挑的项目是"页数最多的第一个"，所以演示库有 S1/S2 时测的是 72 页那份；换库后自动选中唯一的项目。
