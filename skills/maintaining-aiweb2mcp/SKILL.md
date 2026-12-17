---
name: maintaining-aiweb2mcp
description: |
  维护 **AIweb2mcp**（网页版 LLM → MCP 工具封装）项目：部署、配置、适配平台、修 bug、补文档。

  **什么时候用（Trigger when user asks to）:**
  - 部署 / 启动 / 排查 AIweb2mcp（管理台 8789、MCP server、登录态）
  - 改平台适配（加平台、改选择器、改档位）、改归档适配器
  - 改 MCP 工具面（handshake / list_web_llms / webchat）、改会话绑定语义
  - 维护本项目文档（README / docs/）、写 CI、评审 PR
  - 用关键词: AIweb2mcp 维护, 部署, 适配平台, 归档适配器, MCP 工具面, 管理台

  **本 skill 给「接手这个项目的 AI/人」看**：先读红线，再按任务查契约，最后按流程改+验。

---

# 维护 AIweb2mcp：红线 → 契约 → 流程

## 0. 这是什么项目（一句话）

把**用户自己的登录态 + 真浏览器**里的网页版大模型（豆包/DeepSeek/Kimi/千问/智谱/元宝/秘塔/商汤/文心）
封装成 **MCP 工具**（3 个：`handshake` / `list_web_llms` / `webchat`），并提供管理台（React + FastAPI，8789）。

**不是** OpenAI 兼容网关，**不**托管别人的 API key，**不**做多租户 SaaS。

## 1. 不可违反的红线（违反 = 事故）

| 红线 | 具体含义 |
|---|---|
| **MCP 面只 3 个工具** | 不加第 4 个工具；新能力塞进 `webchat` 参数或控制台配置 |
| **下游无感化** | 下游只选平台（`list_web_llms` → `handshake(platform)` → `webchat(token)`）；模型/档位/开关由**控制台配置**决定，握手时**快照冻结**进会话；续接沿用冻结值 |
| **续接第一** | token `calls>=1` 但 cid/url 为空 → **直接拒绝新开**，绝不静默新开会话（曾刷爆账号） |
| **禁止一切瞬移** | 所有点击走 `_human_click`（CDP 缓动 12–22 步 + 微抖）；打字走可配置拟人节奏；禁止匀速；长文（>阈值）直接 `fill` 粘贴 |
| **事件驱动** | 完成判定一律看**事件信号**（发送键停止态/loading 元素/上传就绪）；**不用思考文本/答案文本猜完成** |
| **不删用户数据** | token/归档/会话未经明确允许不得删；批量操作必须先出清单再确认 |
| **测试隔离** | 测试**绝不允许**写真实 `platforms_data.json` / `data/`；用 fixture/临时目录 |
| **失败必须明确抛错** | 不搞静默兜底/回退；出错要能一眼看出哪一步坏了 |
| **只开已有页面** | 探针只连已有页面；禁 `new_page()` 开 about:blank；别乱关用户开着的浏览器 |
| **真实问题测试** | 测试文案用真实问题，不写「测试 7737」这类明摆字样（高风险询问） |

## 2. 动手前必读（按任务查）

| 任务 | 必读 |
|---|---|
| 改平台适配 / 选择器 | `docs/platform-contract.md`（**单一标准**：A1–A6 + B1–B9 + 总则 9 条）+ `docs/platform-models-paradigm.md` |
| 改档位 / 选型 | 同上 + `docs/config-simplification-decision.md`（**只维护真模型+真开关**，其余不维护） |
| 改归档 | `docs/archive-design.md` + `docs/archive-schema.md` |
| 改问答/等待/上传 | `docs/event-driven-wait.md` + `docs/file-upload.md` + `docs/driver-abstraction.md` |
| 改 MCP/会话绑定 | `docs/architecture-token-binding.md` + `docs/token-accounting.md` |
| 改前端 | `docs/project-structure.md` + `docs/refactor-framework.md`（统一入口，不靠自觉） |
| 文档 | `docs/README.md`（索引）——**写机制与坑，不记流水账/时间/临时路径** |

## 3. 环境与入口

```bash
# 服务（管理台 + MCP HTTP 同端口 8789）
./venv/bin/python ui_server.py --host 127.0.0.1 --port 8789
# MCP stdio（给 MCP 客户端直连）
./venv/bin/python server.py
# 单元测试（不改真实数据）
./venv/bin/python -m pytest -q
# 静态检查
./venv/bin/ruff check core/ api/ tools/ && ./venv/bin/mypy core/ api/
# 前端
cd web && npm run build && npx tsc --noEmit
```

**部署前先跑自检**（新增 CLI，2026-12-16）：
```bash
./venv/bin/python tools/aiweb2mcpctl.py doctor
```
输出逐项检查（Python/依赖/配置契约/系统 Chrome/服务/浏览器/登录态），**退出码 0=全过**。
其他子命令：`status` · `platforms` · `config list|get|set` · `archive list|start|status`。

## 4. 平台适配流程（加/改一家）

1. **先探 DOM 再写配置**（只读探测，别边测边改）：确认输入框、发送键、生成信号、回答容器、用户气泡、会话 id 形态。
2. **写 `platforms_data.json`**：按契约字段名填；**选择器是代码事实**（管理台改不了）。
3. **过契约校验**：`load_providers()` 加载即校验，注册平台违规**启动期抛错**。
4. **真机实测（最小化）**：发问级 + 续接级 + 上传拖拽（**只拖不发送**）+ 模型档（**只调不发**）；
   归档**只测 1–2 个会话**，**绝不 list 全量**（DeepSeek 上千条）。
5. **注册驱动**：`core/platforms.py`（显式注册，别靠默认）；归档适配器另在 `core/archive.py` 注册。
6. **写验证记录**：关键结论进 `docs/`（机制 + 坑），别只留在对话里。

**适配器的三种形态**（`core/archive.py`）：
- **API 版**：平台有只读 API → 优先（快）；但**每请求要限速**（`api_request_delay_ms`，默认 1000ms）
- **DOM 版**：无 API 或 API 加密 → DOM 提取（点击触发渲染 / 滚动加载）
- **被动拦截版**：认证由前端自动带（主动 fetch 缺 header → 400）→ `page.on('response')` 等前端自己请求

## 5. 归档的红线

- **绝不并发**：单归档串行 + 每会话间隔（`archive_page_delay_ms`，默认 1500ms）
- **有上限**：启动时传 `limit`（1 = 只归档 1 条）；超实际条数天然安全（迭代器耗尽即停）
- **与浏览器互斥**：浏览器服务在跑时**拒绝**归档（profile 冲突）
- **不重跑上游**：秘塔 `/search/{id}` 会**重跑搜索**（耗 token）→ 只走 `/api/*`

## 6. 配置纪律（2026-12-16 简化后的口径）

- **用户可配的只有两层**：① 档位意图（models/options）② 运行节奏（归档限速/打字节奏/通知…）
- **选择器是代码事实**：管理台不暴露、不承诺可配
- **只维护真模型 + 真开关**：思考/回答/会话模式、平台没提供的档位、页面已无控件的维度 → **不写进配置**（连占位都不留）
- **不维护的档位不写配置** → 控制台只显示真能用的；新增前先问「这个真的适配了吗」
- 回归断言：`tests/test_core.py::test_only_real_models_and_switches_maintained`（改档位口径要同步它）

## 7. 改完怎么验（按改动范围）

| 改动 | 必做 |
|---|---|
| 任何 Python | `./venv/bin/pytest -q`（应 184 passed）+ ruff + mypy |
| 前端 | `npx tsc --noEmit` + `npm run build` + **浏览器实测**（tsc 过了 ≠ UI 对） |
| 平台配置 | 契约校验 + 该平台**最小实测**（1–2 会话，不发消息优先） |
| 文档 | 同步 `docs/README.md` 索引 |

**真实上游实测的边界**：发问会**消耗平台额度**、可能触发风控 → 用户明确要求才发；
否则用「只拖不发送 / 只调不发 / 只读 DOM」的方式验。

## 8. Docker / CI（样板级，勿当真）

- `Dockerfile` / `docker-compose.yml` / `Makefile` 是**形态样板**，**未构建未验证**；
  硬伤见 `docs/docker-caveats.md`（无真 GPU → 指纹破功、登录窗口看不见、通知发不出）。
  **要真部署 = 裸机 + 系统 Chrome + 真 GPU**。
- CI（`.github/workflows/ci.yml`）只跑**可验证的**：pytest / ruff / mypy / 前端 tsc+build；
  **不跑** Docker 构建、不跑真实上游。

## 9. 提交与推送

```bash
git add -A && git commit   # message 用中文，说明「改了什么 + 为什么 + 怎么验的」
git push origin master
```
提交前确认：`git status` 干净、`/tmp` 里没有自己的临时产物、**没有写真实 data/ 与 platforms_data.json**（除非就是这次要改的配置）。

## 10. 遇到坑先查这些

| 症状 | 先看 |
|---|---|
| 平台改版 → 选择器失效 | `docs/platform-contract.md` + 重新探 DOM（**别猜**） |
| 点不动 / 点击超时 | 祖先 `aria-disabled`（Playwright 判子树 disabled）→ `_human_click` 的 CDP 同坐标派发 |
| 等待回答卡住 | 生成信号是否可见（千问类要靠文本稳定判）→ `docs/event-driven-wait.md` |
| 上传不落地 | 拖拽主路径 + 就绪信号（芯片完成态**或**发送键可用）→ `docs/file-upload.md` |
| 会话没绑上 / 串会话 | 续接第一红线 + observer 节点域（按回答卡计数定基线） |
| 登录态丢了 | 平台差异（DeepSeek 在 localStorage、Edge 存 encrypted_value）→ `docs/deepseek-login-migration-pitfall.md` |
| 浏览器打不开（ERR_ECH…） | 系统 DoH 策略文件（`/etc/opt/chrome/policies/managed/dns.json`） |
