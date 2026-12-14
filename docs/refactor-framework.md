# 全仓重构框架规范（钉约束）

> 本文件是重构的单一事实来源。目标：全仓统一管理、无散落重复，
> 代码改动只走统一入口，规范由工具强制（不靠自觉）。

## 框架选型（已定，不换栈）

- **FastAPI + Pydantic 2**：接口层与数据契约（项目已在用，零迁移成本）
- **ruff**：lint + format 唯一工具（`pyproject.toml`）
- **mypy**：渐进式类型检查，先只卡统一层，存量逐步纳入
- **import-linter**：依赖方向强制（基础层 ← 平台层 ← UI/tools）

## 六层架构与统一入口

| 层 | 统一入口 | 规范 |
|---|---|---|
| 0 契约 | `core/errors.py` + `pyproject.toml` | 异常定义归 errors；工具链单点配置 |
| 1 存储 | `core/store.py` | 路径常量、JSON/JSONL 读写只走这里；原子写 |
| 2 配置 | `core/settings_model.Settings` + `core/config.py` 门面 | 字段即类型，Pydantic 校验；`get_*/set_*` 保留签名转发 `_update` |
| 3 平台 | `core/drivers.py`（驱动注册）+ 各平台专属模块 | 选择器/坐标/等待只在平台模块；等待统一事件驱动原语 |
| 3b 浏览器 | `core/browser_spec.py` + `core/hub.py` | 启动参数只走 `persistent_context_kwargs` |
| 4 服务 | `ui_server.py`（待按域拆 Router） | 请求/响应全部 Pydantic 模型；异常走统一处理器 |
| 5 前端 | `web/src/lib/api.ts`（待按域拆） | 类型与后端对齐；路径只在 api 层 |

依赖方向：`tools/ui_server → core 平台层 → core 基础层`，反向禁止（import-linter 已钉）。

## 已完成（检查点）

- [x] 浏览器启动统一（`browser_spec`，四处 launch 收敛）—— `ca509a5` 前
- [x] 商汤侧边栏统一（`sensetime_sidebar`）
- [x] `pyproject.toml` + ruff/mypy/import-linter 三闸接入
- [x] `core/store.py`：路径常量与 JSON 读写统一（原子写）
- [x] `Settings` Pydantic 模型 + config 门面 `_update` 校验；删 `profile_dir` 重复定义
- [x] ruff 存量自动修一批（import 排序/未用导入等 104 处）；修真 bug 两处：
      `ui_server.py` 未导入的 `get_provider`/`sysapi`、`set_notify_flags` 重复导入

## 进行中 / 待办（按层推进，不跳层）

- [ ] ruff 剩余 29 条存量（E501/E702/SIM115/F841 等）：逐文件清理到零
- [ ] `sessions.py` / `tasks.py` / `archive.py` / `hub.py` / `ask.py` 的
      本地 `state.json` 路径与读写改走 `core.store`（本轮仅 config 已迁）
- [ ] 平台注册契约统一：驱动注册（`drivers.py`）与归档适配器注册两套合一
- [ ] `async_driver.py` 等待原语收敛：19 处 `wait_for_timeout/sleep` 归一为
      `wait_until(selector/text, timeout)` 事件驱动入口
- [ ] 选择器收编：秘塔与通用驱动剩余硬编码进平台专属模块
- [ ] `ui_server.py` 按域拆 `APIRouter`（platforms/settings/state/archive/login/tasks）
- [ ] 前端 `api.ts` 按域拆分；巨石组件拆分；i18n key 类型约束
- [ ] mypy 覆盖面从统一层逐步扩大到 `core/` 全量

## 验证纪律

- 每层改完：`pytest` 全量绿（现 160 passed）+ 三闸检查（ruff 新代码零新增、
  mypy 统一层零错、import-linter 全 KEPT）才许提交
- 重构不改行为：接口签名（`get_*/set_*`、MCP 工具面）保持兼容
- 禁止在 `tools/` 或 `/tmp` 另起实现：一切走 core 统一层

## ruff 清零记录（2026-12-15 本轮）

- 全仓 ruff check 清零（180 → 0）：自动修 104 处（import 排序/未用导入）+
  手工修真问题（见各 commit）。format 全仓格式化完成。
- 存储读写全量收敛 core.store：sessions/tasks/archive/cookies/login_gate/
  hub/ask 全部改走 read_json/write_json/append_jsonl；运行态
  login/enabled 统一 core.state_store 唯一入口（原 hub+ask 双份 _state）。
- 保留项（格式器不改、行为不变）：JS 字符串内的选择器表达式按项目既有
  字符串写法保留；长行已拆，无 noqa 豁免新增（login/store 两处 SIM115
  是子进程长驻句柄/自管理临时文件的明确例外，已在行内注明原因）。

## 本轮完成（平台注册 / 等待原语 / 路由按域拆）

- 平台注册合一：新增 core/platforms.py 唯一注册表（驱动+归档一处注册），
  core/drivers.py 退为兼容转发；archive._ADAPTERS 改经工厂懒实例化。
- 等待原语统一：新增 core/waiting.py（wait_until 事件驱动 + settle UI 过渡
  命名入口 + POLL_DELAY 单点）；async_driver/archive/sidebar 散落等待全部归口。
- 路由按域拆：ui_server.py 873→161 行（只剩组装/中间件/main），
  api/ 包 8 个域文件各一 Router 共 48 路由；static catch-all 最后挂载
  （顺序契约，防吞其余域路由）。路由总数与拆分前一致，160 测试兜底。
- mypy 覆盖扩至统一层 7 模块（--follow-imports=skip 口径零错）。

## 收官轮完成（选择器唯一定义 + mypy 全量硬卡）

- 选择器收编：新增 core/selectors_sensetime.py 唯一定义商汤全部 DOM 选择器；
  async_driver 与 archive 的类属性与 JS 内联字面量全部改引用/参数注入（JS 内
  不再出现裸选择器字符串）；observer cfg 增 userSel 项由子类注入。
- mypy 全量：core+api+ui_server 共 42 文件 follow-imports 跟随零错，
  overrides 覆盖面扩至统一层 8 模块并要求签名完整。
- 顺带修存量真问题：cookies.remove_cookies 在当前 Playwright 不存在
  （运行时必错）改 clear_cookies 真实 API；wait_for(state="enabled") 非法值
  改 wait_until(is_enabled) 谓词；observer cfg 残留死变量清理。
