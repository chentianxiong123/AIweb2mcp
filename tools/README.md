# tools/ — 运维工具脚本

独立于 Web 管理台（ui_server.py）的**命令行运维脚本**：不进前端、不进 MCP 工具面，
但排查/清理/初始化时好用。统一放这里。

## 用法通则

- 全部 `./venv/bin/python tools/<脚本>.py ...`（需 8789 服务常驻 + 平台登录态有效）
- 数据目录：`data/`（gitignore，运行时数据）

## 脚本清单

| 脚本 | 作用 | 用法 |
|---|---|---|
| `del_metaso_browser_sessions.py` | 删**秘塔**网页侧边栏会话 | `all` 全删 / `<关键词>` 只删含词 / `--dry` 只列出 |
| `del_sensetime_browser_sessions.py` | 删**商汤**网页侧边栏会话 | 同上（商汤需先展开侧边栏，脚本自动处理） |
| `del_qwen_browser_sessions.py` | 删**千问（国内版）**网页侧边栏会话 | 同上（悬停出菜单→删除此对话→确认） |
| `list_sensetime_sessions.py` | **只读**列商汤侧边栏会话标题（不删任何东西） | 无参全列 / `<关键词>` 只列含词 |
| `del_archive_one.py` | 删**本地归档**单条记录（按 session_id/cid） | 见脚本头注释 |
| `del_archive_all.py` | 清空**本地归档**（data/archive 下会话记录） | 见脚本头注释 |
| `make_bare_profile.sh` | 造一个干净的裸 Chrome profile（登录态重置前用） | `bash tools/make_bare_profile.sh <platform>` |
| `clean_profile_cache.py` | **清 Chrome profile 缓存**（限膨胀，不碰登录态；白名单+运行中拒绝） | 无参=干跑 / `--apply` 真删 / `--apply --include-history` 连历史 / `--json` |
| `aiweb2mcpctl.py` | **运维控制 CLI**（doctor/status/platforms/config/archive） | `doctor`（部署自检）等子命令，见文件头 docstring |
| `start_cdp_browser.sh` | 起一个 CDP 调试浏览器（手动接管/探活） | 见脚本头注释 |

## 边界

- 这些脚本**只改浏览器侧边栏 / 本地 data 目录**，不碰 MCP 工具契约。
- "从头开始" = 先 `del_*_browser_sessions.py`（清浏览器会话）+ `del_archive_all.py`（清本地归档）。
