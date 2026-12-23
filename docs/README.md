# 项目文档

本项目 v0.8.2 已收口（2026-12-23）。本目录保存当前决策、专项设计与阶段验收记录；**汇报 PPT、讲稿、演示录屏等外部汇报材料不入库**。

## 文档入口

1. [根目录 README](../README.md)：产品链路、技术栈、目录结构、快速开始、验收方式与已知限制。
2. [技术决策记录](decisions/README.md)：本地运行环境、LLM 网关 / 前端 / 模板等关键选型。
3. [专项设计](plans/2026-12-20-Agent自动写标工作流与上下文工程设计.md)：AI 自动化写标工作流与上下文工程设计。
4. [阶段验收记录](reviews/README.md)：T04–T47 的实现与验收记录。
5. [界面截图](screenshots/)：当前主要页面的 1440 宽真实页面截图。
6. [样例素材](assets/samples/)：文档解析与规则校验用的样例页面图。

## 目录说明

```text
docs/
├── README.md                  # 本导航页
├── decisions/                 # 技术决策记录（一决策一文件）
├── plans/                     # 专项设计
├── reviews/                   # 阶段验收记录（按日期 + 任务号）
├── screenshots/               # 界面截图
└── assets/samples/            # 样例页面图
```

## 文档约定

- 结论先行；有数字就写数字，没有就写“未测”。
- 当前行为以根目录 [README](../README.md)、[CHANGELOG](../CHANGELOG.md) 和源码为准。
- 新增验收记录放 `reviews/`，命名保持 `YYYY-MM-DD-TNN_主题.md`，并同步补进 [reviews/README.md](reviews/README.md)。
- 新增技术决策放 `decisions/`，命名 `YYYY-MM-DD-主题.md`，并同步补进 [decisions/README.md](decisions/README.md)。
- 不在仓库中存放真实招标文件、投标人敏感信息、密钥，以及汇报 PPT / 讲稿等外部汇报材料。
- 早期初始设计稿、v0.1 范围冻结稿和临时路线图已从当前文档树移除，历史版本可在 Git 记录中查看。