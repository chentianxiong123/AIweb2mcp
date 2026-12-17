# 平台契约标准（归一化）

> 全平台统一标准。代码单一事实来源：`core/config.py` 的 `Provider` +
> `validate()` + `load_providers()` 加载即校验（`_validate_all_contracts`）。
> 本文档与代码一一对应，改标准先改这里、再同步代码和测试。

## 总则（项目实战铁律，违反即事故）

1. **失败必须明确抛错**：无静默兜底、不假装成功、不静默 `new_chat` 丢上下文。
   每条历史事故（超时冒充、续接静默吞、静默 skip 白名单外文件）都源于此。
2. **下游无感、控制台冻结**：模型/开关/范围维度由控制台配置，握手快照冻结进会话；
   同一 token 续接沿用快照，改配置只影响新握手。
3. **事件驱动，禁猜时间**：业务完成只许 `core.waiting.wait_until` 事件谓词；
   UI 过渡只许 `settle` 命名入口；禁止裸写固定毫秒等业务状态。
4. **先选会话再传附件，上传与发送之间绝不 reload/导航/切会话**（商汤单页刷新丢选中会话，实测事故）。
5. **本地错误不冷却平台**：`UploadError`/`BundlerError` 是本地确定性错误，
   不触发 `scheduler.on_error()`；平台冷却只给真上游失败。
6. **全保留 token**：池子只增不删（除会话失效自动清理、用户手动删除）；
   `calls>0` 绝不删（红线）。惰性清理只删 `calls=0` 且超 TTL 的空 token。
7. **选择器唯一定义**：平台选择器只许在配置（`platforms_data.json`）或
   `core/selectors_sensetime.py` 增改，代码内禁裸写字面量（JS 参数注入）。
8. **存储/配置/等待/注册单点**：路径与 JSON 只走 `core.store`；`login/enabled`
   只走 `core.state_store`；等待只走 `core.waiting`；平台注册只走 `core.platforms`。
9. **禁止一切瞬移（全局通用，写死）**：一切点击走 `_human_click`（CDP 缓动轨迹
   12–22 步 + 微抖，全局 input 锁）；一切打字走可配置拟人节奏（阈值内逐字、
   区间随机 + 偶发停顿，禁止匀速、禁止固定 delay）；长文粘贴仅限超过阈值时 `fill`。
   例外仅两类且须注释标明：①`fast_mode`（mock 测试专用）②归档/删除的 JS
   `dispatchEvent`（图标默认隐藏 + ant-modal 拦截，已实测）。

## A. 数据契约（`platforms_data.json` → `Provider`，加载即验）

### A1. 必填组（缺一项即不合规）

| 字段 | 作用 | 缺失后果 |
|---|---|---|
| `name` | 展示名 | 控制台/日志无标识 |
| `url` | 平台入口（`https://…/`） | 导航无目标 |
| `input_selector` | 打字入口 | 找不到输入框直接报错 |
| `message_list_selector` | 回答区（只含回答，不含提问——秘塔实测） | `session_alive` 无从判断、读不到答案 |
| `user_message_selector` | 用户提问落库节点（observer 发送确认） | 旧答案冒充新答案必超时（秘塔事故根因） |
| `ready_selector` | 页面就绪信号 | 缺省回退 `input_selector`（显式回退，不算违规） |

### A2. 登录判定（至少一边，二选一可双配）

| 字段 | 语义 |
|---|---|
| `logged_in_selector` | 可见即已登录（如头像） |
| `logged_out_selector` | 可见即未登录（如登录按钮/文案） |

双边都空 → `check_logged_in()` 抛 `SelectorError`（诚实报错，不猜）。
配一边即可（in 优先，out 兜底），两侧都配更稳：in 出现或 out 消失任一成立。

### A3. 会话续接（二选一，与注册驱动绑定）

| 类型 | 判定 | 必配 | 续接方式 |
|---|---|---|---|
| URL 型 | driver `session_by_url=True`（默认） | `conversation_id_pattern`（含捕获组）+ `conversation_url_fmt`（含 `{base}`/`{id}`） | `goto_session(url)` 直达 |
| 标题型 | driver `session_by_url=False`（商汤） | 无（配置两项可留默认但无效） | `resume(cid)` 点侧边栏按标题前缀匹配；守卫复核标题，不一致抛 `SessionLostError` |

cid 一经绑定**绝不覆盖**：续接轮的普通提问不得被误记为会话标识
（`acf5cf4` 商汤真实事故：把任意 prompt 记成 cid 污染 `test-file-upload`）。

### A4. 回答完成判定（二选一，显式声明）

| 路径 | 配置 | 机制 |
|---|---|---|
| 生成信号 | `generating_selector` | 信号消失 + 稳定轮数（`STABLE_ROUNDS`）→ done |
| 文本稳定 | `fallback_stable_rounds`（>0） | 无生成信号时靠文本连续不变轮数判稳（`FALLBACK_STABLE` 兜底） |

两者皆空 → 不合规。observer 三步不可省（见 B4）。

### A4b. 答案提取策略（声明走哪条，禁止含糊）

回答读取有两条路径，配置必须显式选一条（运行时不猜）：

| 路径 | 配置 | 语义 |
|---|---|---|
| 直取结果区 | `answer_selector`（非空） | 直接读结果区最后节点（思考区/工具栏不混入）；等其挂载最多 ~3s（流式先出文本后挂容器） |
| 消息区切分 | `last_message_only` + `exclude_selectors` | 从消息区文本里按 prompt 切分答案；`last_message_only=true` 只取最后一节点（多轮同构，如秘塔/豆包）；`exclude_selectors` 剔除建议区/工具栏噪声 |

- `answer_selector` 非空优先走直取；为空走切分。两条至少选一（都空等于没声明提取策略 → 不合规）。
- `anchor_normalize=true`（默认）：归一化空白 + 去空括号；平台答案有特殊锚点污染时可关。
- `answer_max_len`：答案截断上限（默认 4000，搜索类平台可放宽到 6000）。

### A5. 能力面（可选声明，声明即完整）

缺省 = 未声明该能力，运行时明确报错、不静默跳过：

| 能力 | 字段组 | 声明完整性 | 未声明时运行时 |
|---|---|---|---|
| 模型档 | `models{list, default, maintained?, selector}` | 声明了必须含 `list`+`default`+`selector`（含 `{model}` 占位）；`maintained` 缺省 = 全维护 | `NOT_MAINTAINED`/跳过（set_model 收 None） |
| 选型维度 | `options{维度: {type, list, default, maintained?, selector/item_selector}}` | `type` 必填（toggle/single）；single 型必填 `selector`+`item_selector`（含 `{value}`）；toggle 型子类自理 | 不动作 |
| 上传 | `upload_box_selector`（弹窗 input）/ `upload_menu_selector`（菜单触发钮，如千问 `[aria-label=添加附件]`）+ `upload_doc_accept`/`upload_image_accept`（后缀白名单，小写带点）+ `upload_image_box_index`（图片口下标或 null）+ `upload_mixed_allowed`（缺省 false） | 任一白名单非空 → `upload_box_selector` **或** `upload_menu_selector` 必填（拖拽主路径二者可空，但白名单声明必须留入口）；qwen 走 `upload_menu_selector` | `UploadError`/`UPLOAD_REJECTED`（MCP 阶段拦截） |
| 思考区 | `thinking_selector` / `thinking_toggle_selector` / `thinking_body_selector` | 三件一组：声明思考区则容器必填；toggle 空 = 默认展开不需点；body 空 = 容器即正文 | 不嗅探思考区 |
| 联网来源 | `websearch_bar_selector` / `websearch_content_selector` / `websearch_ref_selector` | 三件一组：条(content) 必填；bar 空 = 默认展开；ref 空 = 只取标题不取 URL | 不嗅探来源 |

能力结构细则见 `docs/platform-models-paradigm.md`（维度/互斥冻结范式）。

#### A5c. 档位维护裁决（2026-12-16）

**只维护“真模型”与“真开关”**，其余一律不维护（配置里不写、运行时不动作）：

| 类别 | 例子 | 裁决 |
|---|---|---|
| 真模型（可切、已实测） | doubao 快速/专家、qwen Qwen-快速/Qwen3.7-Max、qwen_intl 3 档、zhipu GLM-5.4/5.3/5.3-Flash、sensetime SenseNova-V6.5-Pro | ✅ 维护 |
| 真开关（页面有开关、能点） | deepseek 深度思考/智能搜索、sensetime 深度思考/联网 | ✅ 维护 |
| 思考/回答/会话模式 | kimi 快速/进阶、yuanbao 快速回答/深度思考/专家模式、wenxin 对话/任务、zhipu 极致 | ❌ **不维护**（平台默认即可） |
| 平台未提供的档位 | metaso 深度研究、sensetime SenseNova-V6.5-Video-Beta（视频理解） | ❌ 不维护 |
| 过时控件 | metaso 搜索范围（页面已无 `search-kits_search-range`/`meta-setting-item`） | ❌ 已废除 |
| 技能入口（不是档位） | doubao PPT/生图/写作、wenxin 文档写作/代码应用、yuanbao 生图/生视频/PPT、metaso 文本/好看 | ❌ 不是能力，不进配置 |

后果：
- `models` 只在 **doubao / qwen / qwen_intl / zhipu / sensetime / metaso** 声明；
  **kimi / yuanbao / wenxin** 不声明（= 平台默认档，握手冻结的 model 为空）。
- `options` 只在 **deepseek / sensetime** 声明（全是 toggle 型）。
- 下游 MCP 工具面不变：仍只选平台，模型/开关由控制台配置、握手时冻结。


### A5b. 输入与发送策略

| 字段 | 语义 | 规范 |
|---|---|---|
| `input_selector` | 打字入口 | 多 textarea 平台用 `[contenteditable="true"]` 或具体 id/class；`pick_largest_input=true` 时在候选中取面积最大者（兜底策略，显式声明） |
| `send_selector` | 发送按钮 | 空 = 键盘 Enter 提交（商汤/秘塔实测路径）；非空 = 点该按钮。禁止“按钮点了没反应还假装发送”——必须验证 prompt 落库（B4） |
| `pick_largest_input` | 多输入框择优 | 有多个候选输入框时是否按面积择优；单输入平台填 false |
| `new_chat_button_text` + `new_chat_shortcut` | 新会话入口 | 文本命中优先（包含匹配）；点不到走快捷键（Control 约定，macOS 自动 Meta）；两者皆失效 → `SelectorError`，禁止在旧会话偷发（续接第一） |
| `fast_mode` | mock 快速模式 | 仅测试用（关拟人延迟+稳定轮数）；真实平台必须 false |
| 打字节奏（全局设置） | `typing_max_len` / `typing_delay_min_ms` / `typing_delay_max_ms` | 阈值内（默认 ≤15 字）逐字手打、超过直接 `fill` 粘贴；长文禁止逐字（必超时）；**匀速打字禁止**（固定 delay 最假，一眼机器），每字在区间内随机 + 偶发停顿/连打/标点多停 |

### A6. 选择器写法规范

- 类名选择器优先 `[class*="稳定片段" i]`（前缀片段不含哈希尾，如 `ds-message`）；
  哈希全名（`_container_ea7rh_1`）会随发版漂移，禁止全名写死。
- `message_list_selector` **只含回答区**时（秘塔/DeepSeek 类），
  `user_message_selector` 必须单独配用户区，不可指望消息区包含判定兜底。
- `generating_selector` 须指向**生成中才可见**的元素（停止按钮/loading），
  判稳后隐藏才算完成（商汤 `Stop_container` 实测语义）。
- **首选「发送键状态」作为生成信号**（成熟机制）：同一个发送键在生成中变为
  停止态、完成时变回发送态。Kimi 实测 `div.send-button-container`：
  生成中 class 含 `stop`，完成后消失（输入为空时另有 `disabled`）。
  配 `generating_selector='[class*="send-button-container stop"]'` 即可，
  与商汤 `Stop_container` 同构——**不要用思考文本/答案文本猜完成**。
- `user_message_selector` 命中本轮 prompt 后，observer 用 **DOM 锚定**
  （`compareDocumentPosition`）圈定「prompt 节点之后的回答节点」为本轮答案域，
  跨轮绝不串（Kimi 曾提取上一轮答案）。

## B. 运行时行为契约（driver 必须满足，对所有平台一视同仁）

### B1. 提问主流程顺序（`core/async_ask.py`，不许平台分叉）

```
导航(新会话/续接) → session_alive 守卫 → check_logged_in
→ set_model(仅新建) → set_options(快照状态感知) → 上传(图片>多文件>单文件>file)
→ send → wait_answer(observer 三步) → bind cid(仅首问记)
```

### B2. 续接与失效

- 会话失效（消息区没渲染出历史）→ 删池条目 + 抛 `SessionLostError`，
  **绝不静默 new_chat 丢上线文**。
- 掉登录 → 抛 `LoginExpiredError`（`NOT_LOGGED_IN`），不静默等超时。

### B3. 模型/选项语义

- `set_model` 仅新建会话生效；续接收 None 跳过（会话页无模型 tab，重设必误报）。
- `set_options` 状态感知 + 验证：已是目标态不点、需要才点、点不到才报错
  （`f7dc0ff` 回归教训）；续接也应用快照（页面级 toggle 非会话级）。
- 开关“关” = 页面默认，不入快照；多 toggle 可叠加。

### B4. observer 发送确认三步（防旧答案冒充，不可省）

1. 先等本轮 prompt 在用户区落库（`user_message_selector` 配置优先，无配走消息区包含兜底）；
2. 以该帧为基线（新会话首答基线 = 节点数−1），只看基线后新增 assistant 节点判完成；
3. 无新节点时靠生成信号/文本是否已变判稳，不靠固定等待。

### B4b. 打字与点击拟人（防封号硬规范）

- **鼠标移动禁止瞬移**：一切点击走 `_human_click`（CDP 缓动轨迹 12–22 步 + 微抖，
  全局 input 锁串行）；禁止裸 `locator.click()` 冒充拟人。
- **打字分档**：短文（≤`typing_max_len`，默认 15）逐字键盘事件、间隔
  在 `[typing_delay_min_ms, typing_delay_max_ms]` 内随机，约 8% 长停顿、
  标点后多停、偶发连打；**匀速 `press_sequentially(delay=固定值)` 禁止**。
  长文直接 `fill`，禁止逐字打字（1900 字逐字必超时，Jimmy 压测实测）。

### B5. 附件状态机（统一事件驱动契约，见 `docs/event-driven-wait.md`）

附件就绪的**事件驱动证据**（任一命中即算，禁止固定毫秒猜）：
卡片完成态（脱离进行时 + 文件名/计数对齐）**或发送键出现且可用**
（千问实测：`button[aria-label="发送消息"]` 可用 = 上传完；带附件时
Enter 被拦，必须点发送键，Enter 不算发送证据）。

1. 设置文件前拍输入区快照；
2. 只认输入区新卡片（历史附件卡在消息区，不参与就绪判断）；
3. 新卡含进行时文案（上传中/解析中/理解中）禁止发送；
4. 完成态（脱离进行时 + 文件名/计数对齐，或发送键可用）才放行；超时明确 `UploadError`；
5. 发送后确认 prompt 真进会话，再判回答。

清理草稿待发卡只许点 `FileDisplay_close`，绝不 `reload`。

### B6. 自愈分级（整轮只 1 次，见 `core/async_ask.py` `_HEALABLE`）

- 可自愈：`TimeoutError`（内置 + Playwright 两种类）→ 整轮重导航重试 1 次
  （新 page = 真刷新，不 `page.reload` 以免商汤丢选中会话）。
- 不可自愈直接抛：`UploadError`/`BundlerError`（本地确定性）、
  `LoginExpiredError`/`SessionLostError`、`CaptchaError`（验证码走人工）。
- 重试仍失败照常抛错 + `mark_unhealthy`（下次重建 page），不循环、不藏。

### B7. 错误面（稳定错误码，对外契约）

异常类唯一定义在 `core/driver.py`，码表在 `core/errors.py`（发布后不改名）：

| 异常 | 稳定码 | 语义 |
|---|---|---|
| `LoginExpiredError` | `NOT_LOGGED_IN` | 掉登录，提示重新登录 |
| `SessionLostError` | `SESSION_LOST` | 会话已失效，重新握手 |
| `CaptchaError` | `CAPTCHA` | 验证码（headless 抛，有头等人工） |
| `SelectorError` | `SELECTOR_MISS` | 平台改版/选择器失效 |
| `UploadError` | `UPLOAD_FAILED` | 本地文件/上传失败 |
| `BundlerError` | `BUNDLE_FAILED` | 打包/解码失败 |
| `TaskGateError` | `GATE_BUSY` | 闸门互斥（归档/登录检测/问答冲突） |
| `TimeoutError` | `TIMEOUT` | 等待超时 |
| —（冷却中） | `PLATFORM_COOLDOWN` | 上游冷却，等 N 秒后重试 |
| —（无绑定） | `NOT_BOUND` | token 无绑定，重新握手 |
| —（未维护） | `NOT_MAINTAINED` | 模型/选项未维护 |
| —（bad options） | `BAD_OPTIONS` | 选项默认非法 |
| —（上传拦截） | `UPLOAD_REJECTED` | 平台性质拦截（MCP 阶段，开浏览器前） |
| 未知 | `INTERNAL_ERROR` | 保留原消息 + 落 `mcp_calls.log` |

### B8. 并发与调度

- 同平台串行（锁 key = 平台不是 token）；跨平台真并发。
- 平台由握手选定硬绑定，不换平台、不偷换会话。
- 无本地缓存：每次真打上游（本地命中 = 凭空记账）。

### B9. 归档契约

- 适配器对外只暴露 `iter_sessions(page)` 流式迭代器；平台内部自选
  DOM 路线（加密平台）或 API 路线（明文平台）。
- 归档与浏览器服务互斥（同 profile 不能共用），浏览器在跑直接拒绝（409）。
- 启动类失败必须写进 job（`failed` + `errors.jsonl`），禁止静默卡 `running`。

## C. 接入新平台检查单（照此逐项过，任一不实测不写“已验证”）

1. 只读探 DOM（不发消息）：input / message_list / user 气泡 / 生成信号 /
   登录判定 / 新对话入口 / 会话 URL 形态（URL 型还是标题型）。
2. 一次测试问（经用户同意、复用已有会话优先）：确认回答节点、生成信号消失语义、
   会话 id 落点、验证码形态（如有）。
3. 上传性质实测：静态 file input 有无 / 点击弹框的 accept / multiple /
   双口下标 / 能否混发。无稳定入口→结构化禁用（白名单清空 + 代码/配置双标注原因与解禁条件）。
4. 回填配置并跑 `load_providers()` 校验；缺项一次报全，不带病上线。
5. mock 覆盖该平台形态后，再谈注册进 `core/platforms.py`。

## D. 历史事故索引（本标准每条规则的出处，禁删）

| 事故 | 教训 | 对应规则 |
|---|---|---|
| 秘塔 observer 永假必超时（`userSel` 缺失、消息区只含回答） | 发送确认必须配 `user_message_selector` | A1、B4 |
| 商汤续接把本轮任意 prompt 误记为 cid | cid 只在新建首问记，续接绝不覆盖 | A3 |
| `_clear_uploads` 用 reload 清附件丢选中会话 | 上传全程绝不 reload/导航 | 总则 4、B5 |
| 附件进行时按 Enter 无效、prompt 留在输入框 | 完成态事件驱动才发送 | B5 |
| `UploadError` 也触发平台 300s 冷却 | 本地错误不冷却平台 | 总则 5、B7 |
| 归档启动失败被 `create_task` 吞掉、job 永卡 running | 启动失败必须落 job 状态 | B9 |
| 归档走 `headless→channel=None` 私货必失败 | 浏览器启动唯一走 `browser_spec` 工厂 | 总则 8 |
| 验证码事件驱动改造丢失检测 | tick 同时观察回答与验证码 | B7、B4 |
| 续接不吃快照（`is_new` gate 误挡） | set_options 页面级、续接也应用 | B3 |
| set_options 控件不在会话页时超时误报 | 状态感知：不在页面跳过 | B3 |
| 旧答案冒充新答案（基线在发送前取） | 基线取 prompt 落库帧 | B4 |
| 复制 profile 验证 DeepSeek 已登录失败 | localStorage 类登录不可靠拷贝验证 | 见 deepseek 文档 |
