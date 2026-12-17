# 配置面盘点与简化决策

> 2026-12-16 · AIweb2mcp · 目标：**砍掉不必要的配置复杂度**，只保留真正影响下游使用的旋钮

## 一、背景

10 家平台全适配之后，配置面开始"爆炸"：全局设置 25 个字段、平台级 44 种 key（10 家合计 298 个字段）、
模型/选型维度两套并行的"档位"机制。我自己都被绕晕了：

- 想知道"到底有几套关于设置和模型选择的配置" → 盘出来**4 套**
- 想在前端改个模型档 → 发现**选择器根本不能在管理台改**（只能改 JSON/代码）
- 想调归档速度 → 发现 `api_request_delay_ms` / `archive_page_delay_ms` **前端压根没接口**
- 同一个概念（"档位"）在不同平台语义完全不同：qwen 是真模型、kimi 是思考档、yuanbao 是回答模式、
  metaso 是搜索深度、wenxin 是会话模式 —— 全塞进同一个 `models` 维度

这不是"设置太多"的问题，是**模型缺一层抽象**：把"选择器（代码事实）"和"档位（用户意图）"混在同一份 JSON 里，
还把两种用户完全不同的操作（改档位 vs 改选择器）混在管理台里。

## 二、现状盘点：4 套配置体系

### 体系 1：全局设置（`data/settings.json` → `core/settings_model.Settings`）

**25 个字段**，分 5 组：

| 组 | 字段 | 前端可配？ |
|---|---|---|
| 服务 | host, port, mode, browser, connect_cdp, headless | ✅ 6/6 |
| 调度 | min_interval, max_interval, timeout, idle_token_ttl | ⚠️ 3/4（`idle_token_ttl` 没接口） |
| 打字 | typing_max_len, typing_delay_min_ms, typing_delay_max_ms | ❌ 0/3（前端无） |
| 归档 | archive_page_delay_ms, api_request_delay_ms | ❌ 0/2（前端无） |
| 通知 | notify, notify_captcha, notify_success, notify_failure | ✅ 4/4 |
| 日志/安全 | max_log, password, mcp_auth, ip_whitelist | ✅ 4/4 |
| 外观 | theme, language | ✅ 2/2 |

**真实可配率：17/25 = 68%**。`api_set_settings`（`api/system.py:109`）的 `SettingsReq` 只有 **17 个字段**，
打字节奏和归档限速两个最影响"会不会被风控"的旋钮**只能改 JSON**。

### 体系 2：平台级配置（`platforms_data.json`）

- **44 种 key**，10 家合计 **298 个字段**（平均 29.8/家）
- 其中 **26 种是"选择器/行为"类**：`input_selector` / `send_selector` / `answer_selector` /
  `generating_selector` / `message_list_selector` / `user_message_selector` / `ready_selector` /
  `logged_in_selector` / `logged_out_selector` / `new_chat_selector` / `exclude_selectors` /
  `thinking_*` / `upload_*` / `websearch_*` ……
- **这 26 种管理台一个都改不了**：`api_save_models` / `api_save_options` 只写 `list/default/maintained/meta`，
  `selector` / `item_selector` 是**驱动配置，原样保留**（`core/config.py:352` 注释写明）

也就是说：**用户改得了"档位叫什么"，改不了"档位在哪"**——而平台一改版，失效的恰恰是后者。

### 体系 3：`models` 维度（9 家有）

| 平台 | list | 语义 |
|---|---|---|
| doubao | 快速/专家 | 真模型档 |
| kimi | 快速/进阶 | **思考档**（真模型是 K3.1 Pro/K2.8 Preview，在另一个下拉里） |
| qwen | Qwen-快速/Qwen3.7-Max | 真模型 |
| qwen_intl | Qwen3.7-Plus/Qwen4-Max/Qwen3.8-Max | 真模型 |
| zhipu | GLM-5.4/5.3/5.3-Flash/极致 | 模型 + **思考档混一起**（极致 = 深度思考） |
| yuanbao | 快速回答/深度思考/专家模式 | **回答模式**（不是模型） |
| metaso | 简洁/深入/深度研究 | **搜索深度**（且只在首页有 tab） |
| sensetime | SenseNova-V6.5-Pro/-Video-Beta | 真模型 |
| wenxin | 对话/任务 | **会话模式**（popover 里） |

**问题**：一个维度塞了三种语义（模型/思考/模式），而且 `kimi` 的真模型**不在 models 里**（漏在外面），
`zhipu` 的思考档和模型**混在一张表**。

### 体系 4：`options` 选型维度（只有 3 家有）

- deepseek：深度思考（toggle）、联网搜索（toggle）
- metaso：搜索范围（single，8 个值：全网/互动网页/文库/学术/所有文献/图片/视频/播客）
- sensetime：深度思考（toggle）、联网（toggle）

`maintained` 语义 = "已维护可切"，未维护的明确报 `NOT_MAINTAINED`（`core/mcp.py:340`）。
**这条语义是对的，应该保留并推广。**

### 汇总表

| 体系 | 载体 | 规模 | 管理台可配 |
|---|---|---|---|
| 1 全局设置 | settings.json | 25 字段 | 17/25 |
| 2 平台级 | platforms_data.json | 44 key / 298 字段 | 只改 name/list/default/maintained/meta |
| 3 models | platforms_data.json | 9 家 | ✅ 可改（但语义混） |
| 4 options | platforms_data.json | 3 家 / 16 值 | ✅ 可改 |

## 三、结论：是，配置太繁杂了，但病根不是"字段多"

三句话：

1. **字段多不是病**——44 种 key 里 26 种是选择器，那是**代码事实**，本来就不该让用户在管理台碰。
2. **病根是"可配的配错了东西"**：管理台能改的全是"档位叫什么"（几乎不用改），
   真正会失效的"档位在哪"（选择器）一个都改不了，用户只能改 JSON/改代码。
3. **病根二是"档位语义没分层"**：模型 / 思考档 / 模式 / 搜索范围混在一个 `models` 维度，
   kimi 的真模型甚至漏在维度外 → 下游模型看到 `webchat` 传个 `model=进阶`，
   根本不知道那是思考档还是模型。

## 四、决策（本次落地口径）

**D1. 用户可配的面只留三层，其余归代码**
- **第 1 层 · 档位（用户意图）**：`models` + `options`，管理台可改 list/default/maintained/meta —— 保持现状
- **第 2 层 · 运行节奏（防风控）**：`archive_page_delay_ms` / `api_request_delay_ms` / 打字节奏 →
  **补进 `SettingsReq` + SettingsPanel**，前端可改（现在缺）
- **第 3 层 · 选择器（代码事实）**：26 种选择器**只归代码/JSON**，管理台不暴露、不承诺可配
  → 平台改版时走"重新探索配置"流程（2026-12-16 那次 doubao/qwen/metaso/wenxin/zhipu/yuanbao/kimi 就是这么修的）

**D2. 档位语义分层：`models` 只放"模型本体"，思考档/模式归 `options`**

| 平台 | models（模型本体） | options（思考/模式/范围） |
|---|---|---|
| kimi | K3.1 Pro / K2.8 Preview | 思考档：快速/进阶 |
| zhipu | GLM-5.4 / GLM-5.3 / GLM-5.3-Flash | 思考档：极致 |
| yuanbao | （暂空，模型不可选） | 模式：快速回答/深度思考/专家模式 |
| metaso | （暂空） | 深度：简洁/深入/深度研究 |
| wenxin | （暂空） | 模式：对话/任务 |
| doubao / qwen / qwen_intl / sensetime | 现有不变 | 现有不变 |

> 迁移是**兼容式**：`models` 里的非模型档位先留在原地（不改名、不破坏绑定），
> 新增 `options` 维度时优先复用现有 label，**不要求一次迁完**。

**D3. `maintained` 作为唯一"可用性"开关**（已在契约里，跑通）
- 不在 `maintained` → 明确报 `NOT_MAINTAINED`，**不静默跑偏**
- `default` 必须 ∈ `maintained`（校验器已强制）

**D4. 不引入新的配置层**——不加 YAML、不加 schema 引擎、不加"配置继承"。
44 种 key 一个都不加；能删就删（见下）。

## 五、要删/要合并的（候选清单）

| 项 | 现状 | 建议 |
|---|---|---|
| `typing_max_len` / `typing_delay_min_ms` / `typing_delay_max_ms` | 3 个字段，前端配不了 | 合并成 1 个"打字速度档位"（慢/中/快 → 内部映射），或补进前端。二选一，别既藏又散 |
| `idle_token_ttl` | 1 字段，前端没接口 | 并入调度组暴露，或删（没实际用途就删） |
| `min_interval` / `max_interval` | 2 个字段 | 保留（调度核心） |
| `answer_max_len` / `last_message_only` / `anchor_normalize` / `fallback_stable_rounds` | 4 个行为开关，26 种选择器类里少有的"行为" | 归代码事实，不进管理台；`fallback_stable_rounds` 保留（有平台真需要） |
| `upload_doc_accept` / `upload_image_accept` / `upload_image_box_index` / `upload_mixed_allowed` | 4 字段 | 上传策略已由 `core/upload_policy.py` 统一管 → 平台级这 4 个是重复真相源，**合并到 upload_policy** |
| `new_chat_button_text` / `new_chat_shortcut` / `new_chat_selector` | 3 字段 3 种写法 | 统一成 1 个（新对话入口描述），其余删 |
| `headless`（平台级 9 家都有） | 与全局 `headless` 重复 | 删平台级，全局一个够 |
| `verification_note` / `desc` / `needs_verification` | 说明性字段 | 留（给人看） |
| `connect_cdp` / `mode` / `browser` / `host` / `port` | 全局 | 留 |

**估算**：44 → **约 34 种 key**，298 → **约 230 字段**（-23%）。重点不是数字，是**把"用户改不了还看得见"的东西挪走**。

## 六、落地顺序（建议）

1. **先补缺口**（低风险、高收益）：`archive_page_delay_ms` / `api_request_delay_ms` / 打字节奏 → `SettingsReq` + SettingsPanel
2. **再统一上传策略**：平台级 4 个上传字段并入 `upload_policy.py`（单真相源）
3. **再统一新对话入口**：3 字段 → 1 字段（兼容期内旧字段仍读）
4. **最后才动 models/options 语义分层**：按平台逐个迁（kimi → zhipu → yuanbao → metaso → wenxin），
   每迁一个跑一次发问级实测 + 回归

**不做的事**：不重写配置系统、不加继承、不引入新格式、不动 MCP 三工具面。

## 七、待验证/风险

- 步骤 2/3 动的是"真相源合并"，要确认没有别的代码直接读 `platforms_data.json` 里的旧字段
  （`core/config.py` 的 `Provider` 字段 + `load_providers()` 需要同步）
- 语义分层后，**会话快照**（握手时冻结 models/options）要跟着确认：老会话里存着"进阶"（原 models）
  迁到 options 后，新会话才用新维度——**老会话继续按旧值跑，不得报错**（续接第一红线）
- 下游模型看到的 `model` 参数语义要写进 MCP docstring：它到底传"模型"还是"思考档"

## 八、执行结果（2026-12-16 已落地）

**① 全局设置**：补 `archive_page_delay_ms` / `api_request_delay_ms` / 打字节奏 3 项进
`SettingsReq` + `api_settings` + SettingsPanel（「运行节奏」分组 + 中英 i18n）→ 22/25 可配。

**② 平台级瘦身**：44 → **30 种 key**，298 → **240 字段**。

**③ 档位简化（用户决策：不做细致化选项，只维护适配过的）**：

| 平台 | models（维护） | options（维护） |
|---|---|---|
| doubao | 快速、专家 | — |
| qwen | Qwen-快速、Qwen3.7-Max | — |
| qwen_intl | Qwen3.7-Plus、Qwen4-Max、Qwen3.8-Max | — |
| zhipu | GLM-5.4、GLM-5.3、GLM-5.3-Flash | — |
| sensetime | SenseNova-V6.5-Pro | 深度思考、联网 |
| metaso | 简洁、深入 | — |
| deepseek | — | 深度思考、智能搜索 |
| kimi / yuanbao / wenxin | —（思考/回答/会话模式 → 不维护，用平台默认） | — |

**废除**：metaso 深度研究、metaso 搜索范围（页面已无控件）、sensetime Video-Beta、
zhipu 极致、kimi 快速/进阶、yuanbao 快速回答/深度思考/专家模式、wenxin 对话/任务。

**原则落地**：不维护的档位**连占位都不写进配置** → 控制台只显示真能用的档位，
用户不会选到点不动的选项；`tests/test_core.py::test_only_real_models_and_switches_maintained`
锁死该口径防回流。

**MCP 工具面不变**：仍只选平台（`handshake(platform)`），模型/开关由控制台配置、握手冻结。

## 九、一句话结论

**配置不是"太多"而是"层错了"**：让用户能配的只有**档位**和**节奏**（意图），
选择器（代码事实）归代码、维护期靠"重新探索配置"流程修；
档位再按**模型 / 思考档 / 模式**分开，语义清楚后，字段自然减三成。
