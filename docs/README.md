# docs/ — 文档索引

> AIweb2mcp 的设计文档与决策记录。**规则：文档写机制与坑，不记流水账、不记 /tmp 路径与时间流水。**

## 先看这两篇

- **[intro.md](intro.md)** — 项目简介（是什么 / 为什么 / 怎么用 / 特色 / 边界）· 一页读完
- **[platform-contract.md](platform-contract.md)** — 平台契约（**改适配前必读**）

## 读哪篇？（按任务找）

| 我要做… | 看这篇 |
|---|---|
| 改平台适配（加平台/改选择器） | [platform-contract.md](platform-contract.md) · [platform-models-paradigm.md](platform-models-paradigm.md) |
| 懂模型/选型维度怎么组织 | [platform-models-paradigm.md](platform-models-paradigm.md)（含 2026-12-16 简化裁决：只维护真模型+真开关） |
| 懂配置怎么分层、哪些能配 | [config-simplification-decision.md](config-simplification-decision.md) |
| 改归档（适配器/流程/字段） | [archive-design.md](archive-design.md) · [archive-schema.md](archive-schema.md) |
| 改问答链路（observer/等待/上传） | [event-driven-wait.md](event-driven-wait.md) · [driver-abstraction.md](driver-abstraction.md) · [file-upload.md](file-upload.md) |
| 懂 MCP 工具面/握手/会话绑定 | [architecture-token-binding.md](architecture-token-binding.md) · [token-accounting.md](token-accounting.md) |
| 懂调度/冷却/闸门 | [scheduling.md](scheduling.md) · [concurrency.md](concurrency.md) |
| 懂浏览器指纹/反检测 | [browser-stealth.md](browser-stealth.md) · [fingerprint-browsers.md](fingerprint-browsers.md) |
| 懂项目结构/重构规范 | [project-structure.md](project-structure.md) · [refactor-framework.md](refactor-framework.md) |
| 部署到 Docker（**不推荐**） | [docker-caveats.md](docker-caveats.md)（先读硬伤再决定） |
| 迁移登录态 | [deepseek-login-migration-pitfall.md](deepseek-login-migration-pitfall.md) |

## 分类

### 契约与决策（**改代码前必读**）
- [platform-contract.md](platform-contract.md) — 平台契约单一标准（数据 A1–A6 + 运行时 B1–B9 + 总则 9 条）
- [platform-models-paradigm.md](platform-models-paradigm.md) — 模型/选型维度范式 + 各平台现状表
- [config-simplification-decision.md](config-simplification-decision.md) — 配置面盘点与简化决策（已执行）
- [refactor-framework.md](refactor-framework.md) — 全仓重构的钉约束（统一入口，不靠自觉）

### 机制说明
- [archive-design.md](archive-design.md) · [archive-schema.md](archive-schema.md) — 归档设计与数据契约
- [event-driven-wait.md](event-driven-wait.md) — 事件驱动等待（不用固定毫秒猜）
- [driver-abstraction.md](driver-abstraction.md) — 驱动抽象层
- [file-upload.md](file-upload.md) — 上传（拖拽主路径）
- [bundler.md](bundler.md) — 大文件打包直传（零 token）
- [architecture-token-binding.md](architecture-token-binding.md) — 握手/会话绑定/快照冻结
- [token-accounting.md](token-accounting.md) — token 账口径
- [scheduling.md](scheduling.md) — 调度/冷却/闸门
- [concurrency.md](concurrency.md) — 同平台串行/跨平台并发
- [captcha-event.md](captcha-event.md) — 验证码事件处理
- [answer-citations.md](answer-citations.md) — 答案来源字段口径
- [browser-stealth.md](browser-stealth.md) · [fingerprint-browsers.md](fingerprint-browsers.md) — 指纹与反检测
- [profile-bloat.md](profile-bloat.md) — **profile 膨胀控制**（缓存物理隔离：`--disk-cache-dir` 指向独立目录；**不删缓存**）
- [project-structure.md](project-structure.md) — 目录结构与职责
- [platform-support.md](platform-support.md) — 多端适配清单（Windows/macOS/Linux，代码适配未实机测）

### 专项记录（坑）
- [deepseek-login-migration-pitfall.md](deepseek-login-migration-pitfall.md) — DeepSeek 登录态在 localStorage 的迁移坑
- [metaso-archive-api.md](metaso-archive-api.md) — 秘塔归档 API 与「别导航 /search/{id}」陷阱
- [sensetime-dom-archive.md](sensetime-dom-archive.md) — 商汤 DOM 归档
- [docker-caveats.md](docker-caveats.md) — Docker 硬伤（无真 GPU/登录看不见/通知发不出）

### 归档区
- [old/](old/) — 历史方案（已落地或已否决，保留上下文）
- [reference/](reference/) — 外部项目调研（参考项目沉淀，非本项目规范）

- [`完结.md`](完结.md)：收官总结
