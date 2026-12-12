# 平台驱动抽象：加新供应商只需 3 步

主流程（`core/async_ask.py`）只依赖 `core/drivers.py` 的 `get_driver(platform)`，
**不 import 任何具体驱动**。会话 / 用量日志 / MCP 工具全部是平台参数化
（`platform` 是参数），所以换/加供应商不用改这些通用层。

## 抽象边界

```
通用层（平台无关，复用）
├─ scheduler.py    per-platform 锁 + 冷却（platform 参数）
├─ sessions.py     会话池（token → 上游会话，含绑定的平台/模式/选型快照）
├─ tasks.py        任务日志（log_task：运维事实，不记 token；用量在归档时算）
├─ mcp.py          aiweb2mcp_handshake/webchat/list_web_llms（配置驱动，非硬编码）
└─ drivers.py      get_driver(platform) 注册表

平台相关（每个供应商一份）
└─ async_driver.py  秘塔驱动（选择器/DOM 交互，接口对齐下面）
```

## 加新供应商 3 步

1. **实现驱动**：参考 `core/async_driver.py` 的 `AsyncWebDriver`，实现接口
   `new_chat / set_model / send / resume / goto_session / current_cid / wait_answer / pick_input`
   （驱动类构造签名：`(page, provider, headless=False)`）。

2. **注册**：在驱动模块导入时 `register("<平台key>", 驱动类)`，例如：
   ```python
   from core.drivers import register
   register("doubao", DoubaoDriver)
   ```

3. **加配置**：在 `tutor_platforms_data.json` 加条目（URL / 登录 / 模型 / 选型维度 / 思考区），
   然后在管理台启用 + 登录。

之后下游握手时就能选它（`list_web_llms` 会列出来），`webchat` 自动生效。

## 任务日志口径（运维事实，不记 token）

每次调用记一条（`data/tasks.json`，保留 10000 条，落盘重启不丢）：

```
task_id / platform / status / ts / duration_ms / consumer / client_name / model / error / url
```

- 这是**任务日志**（排障用）：谁调的（consumer/自报名 client_name）、用的哪个模式、
  成败、耗时、失败证据（error + url）。
- **不记 token**：用量统计已迁到归档（`core/archive.py`，归档落盘时估算，
  口径见 `docs/token-accounting.md`）。运行时零记账。

总账 `data/usage.json`（归档时累加）：
`message_count / tokens_in / tokens_out / by_platform.{platform}`。
