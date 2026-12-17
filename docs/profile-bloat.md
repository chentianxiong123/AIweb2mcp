# Profile 膨胀控制（2026-12-17 最终方案：缓存物理隔离）

> 取代 `docs/old/profile-bloat.md`（种子+symlink 方案已废弃）。**也取代了
> 2026-12-17 早先的"清缓存"方案**——那是**刷盘**（删了浏览器一跑又写回来，
> 且频繁删有 profile 损坏风险），用户已否决。
> 本方案是**让缓存物理写不到登录态 profile**，不是删。

## 实测根因（2026-12-17）

`data/` 涨到 **599M**，其中 Chrome profile 581M。膨胀源：

| 目录 | 体积 | 性质 |
|---|---|---|
| `Default/Cache` | 259M | **HTTP 资源缓存**（无限增长，跟使用量成正比） |
| `Default/Code Cache` | 192M | **V8 编译缓存**（无限增长，跟脚本量成正比） |
| `optimization_guide_model_store` | 43M | Chrome 内置模型（**一次性**，下载完稳定） |
| `component_crx_cache` | 21M | 组件包（**一次性**） |
| `WidevineCdm` | 21M | DRM（**一次性**） |
| `GPUCache` 等 | ~几 M | 小项 |

**无限增长的只有 Cache + Code Cache（合计 451M）**；一次性组件（85M）下载完就不再长。

关键认识：**删缓存没用**（浏览器一跑又写回来 = 刷盘），且频繁删还有 profile 损坏风险。
真正要做的是**让这两个无限增长项物理写不到登录态 profile**。

## 方案：`--disk-cache-dir` 官方参数（对照实验证实）

Chrome 启动参数 `--disk-cache-dir=<独立目录>` **同时重定向 HTTP Cache 和 Code Cache**
（Chromium 内部两者共用同一 disk-cache backend 路径）。对照实验（加载 3 个真实大站）：

| | 不加 `--disk-cache-dir` | 加 `--disk-cache-dir=B` |
|---|---|---|
| `Default/Cache` | 16M **写进 profile** | **0**（挪到 B） |
| `Default/Code Cache` | 480K **写进 profile** | **0**（挪到 B） |
| profile 总量 | 20M | **3.2M** |

**结论**：缓存不再写进登录态 profile（`Cache`/`Code Cache` 归 0），
profile 只剩登录态 + 站点数据（实测 3M 级），不再膨胀。

## 实现（代码事实，不进管理台）

- `core/config.py::cache_dir()` —— 独立缓存目录，自动选择：
  1. **tmpfs（`/dev/shm/aiweb2mcp-cache`）优先**：写内存不写磁盘（真正避免磁盘刷盘），
     重启自清（缓存本来就是临时可再生）；`/dev/shm` ≥1G 才用（实测 7.6G）
  2. **磁盘回退** `data/profiles/cache/`：gitignored，不污染登录态 profile
  3. 环境变量 `AIWEB2MCP_CACHE_DIR` 强制覆盖
- `core/browser_spec.py::persistent_context_kwargs()` —— 注入
  `--disk-cache-dir=<cache_dir()>` + `--disk-cache-size=65536`（64MB 上限，
  单位 KB，防独立缓存目录无限长）。
  覆盖 browser/hub/archive/login 全部 persistent 路径；**CDP 模式不经过**
  （连用户真浏览器，不动其 profile）。
- **不违反"单一 profile"决策**：profile 目录仍是唯一登录态真相源；
  缓存由 Chrome **官方参数**重定向，无种子/工作副本/symlink。

## 安全边界

- **登录态目录（Cookies/Local Storage/IndexedDB/Sessions/Preferences/Network）原样留在 profile**，
  缓存隔离不触碰它们——与登录态**完全解耦**。
- 一次性组件（optimization_guide/component_crx/Widevine，85M）留在 profile 可接受
  （下载完稳定，不无限增长）。
- `--disk-cache-dir` 只影响磁盘缓存路径，不影响登录态、不影响站点能看到的
  JS 行为（网站读不到启动参数，仅 chrome://version 可见），对反检测零影响。

## 已验证

- 对照实验：`--disk-cache-dir` 让 `Default/Cache`、`Default/Code Cache` 均归 0
- 经 `persistent_context_kwargs()`（生产路径）注入，tmpfs 缓存目录启动正常
- `cache_dir()` 默认 = `/dev/shm/aiweb2mcp-cache`（tmpfs 7.6G）
- 契约测试 `tests/test_cache_isolation.py`（4 个：注入/不指向 profile/上限/禁刷盘模块）
- 全量 pytest 通过

## 禁止回归

- ❌ **禁止**在浏览器启动路径引入"删 profile 缓存/清缓存"模块（刷盘方案，用户否决）
  —— `tests/test_cache_isolation.py::test_no_profile_cleanup_import` 锁死
- ❌ 禁止删 `--disk-cache-dir`（那是唯一能让缓存写不到 profile 的官方手段）
