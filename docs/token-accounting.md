# Token 记账口径（定版）

> **当前唯一口径**：网页版上游不回传 `usage`，我们在**归档落盘时**按字符估算
> 输入/输出 token，按平台累加进 `data/usage.json`。
>
> **只算正文，不算缓存、不算检索注入、不拆思考区单列**（2026-12 定版）。
> 本文档是口径的唯一事实源；`core/archive.py` 的 `estimate_tokens` / `record_usage`
> 就是全部实现（没有第二个记账入口）。

## 为什么归档时才记

- **运行时零记账**：提问主链路只负责抓回会话，不算账（降低开销与暴露面）。
- **没有本地缓存**：曾有过 `CacheRoute`（prompt hash → answer，TTL 600s），
  命中就跳过上游——但那时上游一个 token 都没消耗，记账=凭空造账。已删除。
  所以**上游没被问 = 账上零消耗**，不存在「记了假账」的分支。

## 三个字段，没有第四个人

`data/usage.json`（总账 + 按平台分项）：

```json
{
  "message_count": 54,
  "tokens_in": 590,
  "tokens_out": 19793,
  "by_platform": {
    "metaso": { "message_count": 54, "tokens_in": 590, "tokens_out": 19793 }
  }
}
```

| 字段 | 口径 | 来源 |
|---|---|---|
| `message_count` | 归档消息条数（user + assistant） | `record.usage` 累加 |
| `tokens_in` | **所有 user 消息正文** 的字符估算 | 抓回的 user 消息 |
| `tokens_out` | **所有 assistant 正文 + 全部 thinking stages** 的字符估算 | 抓回的 assistant 消息（思考区并入输出，不单列） |

## 估算系数（`estimate_tokens`）

```
汉字（一、4E00–9FFF + 扩展 A）：1 字 = 1 token（系数 1.0）
其余（英文/标点/数字/空格）：  2 字 = 1 token（系数 0.5）
结果 < 1 时保底 1
```

- **高估口径**：system prompt / 消息封装 / 词合并等开销拿不到，按正文估会系统性偏低，
  系数往「每 token 字符数偏小」一侧凑整（比官方实测偏高 60%+），宁可多算不可漏算。
- 参考值：DeepSeek 约 0.6 字/汉字 token、Qwen 约 1.5 字/汉字 token（2026-12 查证）。

## 明确**不**估算的部分（有意为之，不是漏算）

| 不算的 | 理由 |
|---|---|
| **缓存/前缀命中**（`cached_tokens`） | 上游机制，网页版抓不到命中量；不折算任何字段 |
| **检索注入**（秘塔搜索塞进上下文的 N 条结果） | 正文抓回后已含于 user/assistant 消息；不单独估算来源摘要长度 |
| **思考区单列**（`thinking_tokens`） | 并入 `tokens_out`（它是输出的一部分），不再拆字段 |
| **本地缓存命中** | 本地缓存已删，不存在「没打上游却记账」的分支 |

> 历史口径里曾有 `cached_tokens / retrieved_tokens / thinking_tokens / history_before`
> 一整套账本 + 累积公式——**已全部废弃**（代码无实现）。旧描述见 `docs/old/`。

## 谁记、何时记

```
append_record(platform, record)      # 归档落盘（每个会话一个 JSON）
  └─ record_usage(platform, record)  # 同一入口累加 usage.json
       ├─ tokens_in  = Σ estimate_tokens(user 消息正文)
       └─ tokens_out = Σ estimate_tokens(assistant 正文 + 每个 thinking stage)
```

- 写 `usage.json` 失败**不抛**（统计不该毁掉已抓到的归档数据），记 `errors.jsonl`。
- thinking 字段兼容两种形状：秘塔 dict（`{type, text, ...}`）/ 商汤 DOM 占位空串（`[""]`），
  不是 dict 就按裸文本估（空串 = 0 token，不影响账）。

## 与「答案引用来源」的边界

`sources`（url/title/snippet/date）**不参与 token 账**——它只有两个用途：

1. **回调给调用方**（`webchat` 返回），供下游核验事实；
2. 归档 JSON 里留档，人可读。

检索注入的 token 不单独估算（见上表），这是定版口径，不是遗漏。
