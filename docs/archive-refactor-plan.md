
---

## 七、来源抓取（websearch）落地（2026-12-10）

### 7.1 商汤：搜索提示条 → 来源面板 → 来源列表

**DOM 结构（实测 2026-12-10）**：

```
联网搜索回答下：
  搜索提示条（toggle）: [class*="websearch" i]
    class: PopAI_websearch__GZEBa
    文案: "找到了 N 篇资料作为参考"
    ↓ 点击展开
  来源面板: [class*="chatContentWebSearch" i]
    每行: 标题 / 来源 / 角标号
```

**归档路径**（`SenseTimeAdapter`）：
1. `fetch_session` → `_expand_all_websearch(page)`：点开当前页所有**未展开**的搜索提示条
2. `_read_messages(page)`：user 消息向上 6 层找已展开的 `chatContentWebSearch`，
   同轮次配对，抓全文（4000 字内）
3. `_parse_sources(bar_text, expanded_blocks)`：按行拆成
   `[{title, source, url, snippet, date}]`，挂 user 消息 `sources`

**验证**：2022 诺经济学奖 → 4 篇来源（新华每日电讯/央广网/中新网/人民日报）全部抓进。

### 7.2 秘塔：引用来源（API 原生，已接好）

秘塔走 **API 路线**，`/api/session/{sid}` 返回的 `result.references` 里
直接带来源列表（`title / link / snippet / date / publish_date / author /
article_type`），`_build_messages` 已逐条挂到 assistant 消息 `sources`，
不需要 DOM 展开。

### 7.3 注意事项

- 搜索提示条是 **toggle**：未展开 → 点一下展开；已展开 → 再点收起（来源从 DOM 消失）
- 归档前必须展开，否则 `chatContentWebSearch` 不在 DOM 里
- 展开后**不要**再点（会收起）
