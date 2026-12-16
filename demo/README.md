# 演示产物

两份真实招标文件跑完整条流水线（解析 → 台账 → 大纲 → 逐章生成 → 规则检查 → 导出）得到的投标文件，
以及界面画面（上传 / 台账 / 大纲 / 单章重跑 / 章节编辑 / 版本历史 / 检查与待填清单 / 报价核对 / 技术参数 / 投标人资料 / 素材库），用来直观检查版面和内容密度。

| 文件 | 说明 |
| --- | --- |
| `samples/S1_服务类_投标文件.docx` | S1：2026-2027 经开区职工会员普惠活动，72 页，服务类，22 章，约 1.07 万字 |
| `samples/S2_工程类_投标文件.docx` | S2：密云区太师屯镇龙潭沟供水工程，210 页，工程类，16 章（含 2 个二级格式章），约 1.36 万字 |
| `samples/S1_自查表.docx` | S1 的检查报告：三态统计与结论、必须修（含怎么改）、无法核验原因、待填清单（按章汇总）、24 条逐条明细，3 页 |
| `preview/自查表_摘要页.png` | 上面那份自查表第 1 页：摘要表 + 必须修 + 无法核验 |
| `preview/S1_预览.pdf`、`preview/S2_预览.pdf` | 上面的 docx 用 LibreOffice 渲染出的 PDF，方便不装 Word 也能看 |
| `preview/S2_目录.png` | 目录页：两级标题、点线、页码（页码由渲染结果回填） |
| `preview/S2_投标函附录.png` | 照录表格还原：8 行 5 列，纵向合并的单元格已并回 |
| `preview/S1_封面章.png` | 空格式章：台账信息填成表格，不再是空壳 |
| `preview/界面_项目列表.png` | 上传招标 PDF，列表看状态、页数、章节、问题数和进度 |
| `preview/界面_读标台账.png` | 事实 / 评审因素 / 否决清单三个分段表，事实带页码与核验状态，页头汇总「评审因素 21 条」 |
| `preview/界面_评审因素类型.png` | 评审因素表带「类型」列：评分（蓝，带分值）/ 否决·规则（灰）；S1 的 21 条里 14 条否决、7 条评分 |
| `preview/界面_读标自检.png` | 台账页顶部的读标自检：招标文件自己前后对不上的地方（限价 300 万 vs 320 万、工期 120 天 vs 90 天、截止时间差一天），每条给两处原文与页码 |
| `preview/界面_大纲正文.png` | 章节按序排列，标策略与字数，可展开看正文、整体重跑；统计卡带模型调用次数与 token |
| `preview/界面_单章重跑.png` | 展开任意一章可「重跑本章」，只重写这一章并重算整份检查 |
| `preview/界面_章节编辑.png` | 「编辑内容」直接改段落与表格单元格，保存后整份检查重算 |
| `preview/界面_版本历史.png` | 「历史」列出最近 20 版，可预览正文并一键恢复；保存冲突由 version 锁拦截 |
| `preview/界面_检查导出.png` | S1 检查页的三态筛选与导出区：导出按钮、下载成品、导出自查表；上方是待填清单 |
| `preview/界面_导出历史.png` | S1 导出区展开：导出按钮与模板说明、两条历史（一条标「最新」）、每行可下载/删除、底部可清理旧版（保留最新一份） |
| `preview/界面_S2导出核对.png` | S2（210 页）勾选核对页码导出后的检查页：历史里那份成品标「已核对页码」，R19 通过 |
| `preview/界面_报价核对.png` | 检查页录入投标总价与分项报价，保存后即时重算 R15 限价与 R16 分项合计 |
| `preview/界面_技术参数对照.png` | 项目级技术参数对照：参数项/招标要求/投标响应/偏离结论，负偏离由 R12 拦截 |
| `preview/界面_素材库.png` | 全局业绩与人员底稿：R10 数业绩份数，R11 核关键岗位、证书编号与有效期 |
| `preview/界面_24条规则.png` | 24 条规则逐条结果：能判的给结论，缺数据给原因，不把算不准写成通过 |
| `preview/界面_位置清单.png` | R21 展开「11 处位置」：逐章列出命中位置与线索，点「去这一章」跳到大纲对应章 |
| `preview/界面_待填清单.png` | 检查页顶部的待填清单：65 处占位符 / 37 个位置，带章节、位置、次数与片段 |
| `preview/界面_投标人资料.png` | `/bidder` 单行资料，供回填生成建议值，不发给模型 |
| `preview/界面_填入已知项.png` | 待填清单「填入已知项」：先 dry-run 预览，confirm 后批量回填并重算检查 |
| `preview/界面_分段重跑.png` | 台账页可按当前分段（项目信息/评分/否决）单独重跑，异步合并后刷新台账与检查 |
| `preview/界面_逐条填入.png` | 待填清单行内逐条填入：定位到章节/段落/单元格，保存后重算检查并留 `fill` 版本 |
| `preview/界面_标书体检.png` | /bidcheck 上传别人做好的 .docx（选 S1 对照），同一套 24 条规则跑一遍（S1 对照 S1 为 18 通过 / 2 必须修 / 4 无法核验，R03 通过）：签字盖章、占位符逐条列出并标“第几页”，只统计评分项不把否决条款算进来；页头给总页数与“其中 1 章只有标题”，上传区带「语义匹配（数据出境）」勾选项，默认不勾 |
| `preview/界面_标书体检_红章.png` | 体检一张贴了红章的仿真标书：页头写明“3 个章节的页面检出红色印章（本地识别，不判真伪）”，R21 报“3 章未落实；另有 3 章页面已检出印章，未计入” |
| `公司模板示例.docx` | 可在检查页「上传公司模板」试用的样例：页边距上 3.2 cm、Heading 1 18pt，页眉写「某某建设工程有限公司」。导出只继承它的样式与页眉，正文一行都不会带进来 |
| `fixtures/A_规范样式_投标文件.docx` | 仿真标书：19 章全用「标题 1」样式，报价表是真 Word 表格，页脚有 PAGE 域，签字盖章位是下划线 |
| `fixtures/B_无样式_投标文件.docx` | 同一套文字，标题只是加粗居中段落、正文大量「1.」「一、」编号行——模拟手排版，用来测体检的切章退化 |
| `fixtures/C_图片章_投标文件.docx` | 同 A 的排版，第 1、16、17 章贴了红色印章图片，第 2 章留空盖章位——用来验 R21 的红章抵扣 |

三份 fixture 由 `eval/make_sample_bids.py` 生成，结论见 `docs/reviews/2026-12-15-T43_仿真标书压测.md`。

## 网页演示

```powershell
# 第一次：建库、起 PG、装前端依赖
pwsh deploy\local\pg.ps1 start
uv run python -m app.cli migrate
cd frontend; npm install; cd ..

# 构建前端（或开发时用 npm run dev，5173 端口，API 反代到 8000）
cd frontend; npm run build; cd ..

# 起 API + 内置 worker
uv run python -m app.cli serve --port 8000
# 浏览器打开 http://127.0.0.1:8000 ，拖入一份招标 PDF
```

一份 72 页的招标文件从上传到 `可导出` 约 5 分钟（抽取和逐章写作都调模型）。同名文件再次上传会复用同一个项目、清空旧产物后重跑。

## 命令行复现

```powershell
# 1. 解析招标 PDF
uv run python -m app.cli parse samples\6055594244948.pdf --out data\parse_s2.json

# 2. 抽台账/评分/否决条款（需要 LLM 网关）
uv run python -m app.cli extract samples\6055594244948.pdf --out data\extract_s2.json

# 3. 生成大纲
uv run python -m app.cli outline --extract data\extract_s2.json --out data\outline_s2.json

# 4. 逐章生成
uv run python -m app.cli gen --outline data\outline_s2.json --facts-from data\extract_s2.json `
    --parse data\parse_s2.json --out data\gen_s2.json

# 5. 检查（CLI 用上下文 JSON；网页和 worker 走同一份 build_context）
uv run python -m app.cli check --context data\ctx_demo.json
uv run python -m app.cli export --gen data\gen_s2.json --facts-from data\extract_s2.json `
    --out data\exports\s2_标书.docx --toc

# 6. 看效果
pwsh deploy\local\preview_docx.ps1 data\exports\s2_标书.docx -PngPages 6
```



