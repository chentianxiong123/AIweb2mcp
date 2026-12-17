# Profile 膨胀控制（2026-12-17 新版机制）

> 取代 `docs/old/profile-bloat.md`（种子+symlink 方案已废弃删除）。现行为**单一 profile 目录**，
> 本文件描述当前的膨胀来源与**控制手段**。

## 实测数据（2026-12-17）

清理前 `data/` 涨到 **599M**，profile 目录结构：

| 目录 | 体积 | 性质 |
|---|---|---|
| `Default/Cache` | 259M | 纯 HTTP 资源缓存 |
| `Default/Code Cache` | 192M | 纯 JS 编译缓存 |
| `optimization_guide_model_store` | 43M | Chrome 内置模型 |
| `component_crx_cache` | 21M | 组件包缓存 |
| 其余（GPUCache/Safe Browsing/…） | ~10M | 杂项缓存 |
| **小计（可清）** | **~525M** | **与登录态完全无关** |
| `Default/IndexedDB` 等 | ~14M | 站点数据 |
| `Cookies` / `Local Storage` / `Sessions` / `Preferences` | ~几 M | **登录态，绝不能删** |

**结论**：膨胀的 90%+ 是 Chrome 运行时自动生成的缓存。这些目录**网站 JS 读不到**
（浏览器沙箱隔离），删了对指纹、登录态、风控**零影响**。

## 控制手段（三道）

1. **启动参数限流**（`core/browser_spec.py::BROWSER_ARGS`）：
   `--disk-cache-size=65536`（64MB，单位 KB）——限制 HTTP 磁盘缓存上限。
   默认无上限，所以才一路涨到几百 M。只影响磁盘缓存，不影响登录态。
2. **启动前兜底清理**（`core/browser_spec.py::persistent_context_kwargs`）：
   每次 `launch_persistent_context` 前调 `maybe_clean()`——缓存超 256MB 阈值就清一次。
   覆盖 browser/hub/archive/login 全部 persistent 路径；CDP 模式不经过（连用户真浏览器，不动其 profile）。
3. **手动/定时清理**（`tools/clean_profile_cache.py`）：
   ```bash
   ./venv/bin/python tools/clean_profile_cache.py            # 干跑（只报告）
   ./venv/bin/python tools/clean_profile_cache.py --apply    # 真删（Chrome 运行时自动拒绝）
   ./venv/bin/python tools/clean_profile_cache.py --apply --include-history  # 连历史一起清
   ```

## 安全边界（删错 = 掉登录态，必须按白名单）

- **✅ 可删**（白名单，`core/profile_cleanup.py::SAFE_CACHE_DIRS/SAFE_ROOT_DIRS`）：
  `Cache` / `Code Cache` / `GPUCache` / `DawnWebGPUCache` / `GraphiteDawnCache` /
  `Service Worker/{CacheStorage,ScriptCache}` / `optimization_guide_model_store` /
  `component_crx_cache` / `Safe Browsing` / `segmentation_platform` / `ShaderCache`
- **❌ 绝不删**（`PROTECTED_NAMES`）：`Cookies` / `Local Storage` / `IndexedDB` / `Storage` /
  `File System` / `Network` / `Sessions` / `Preferences` / `Login Data` / `Web Data` /
  `Extensions` / `Bookmarks` / `History`（历史默认不清，显式 `--include-history` 才清且仍不碰登录态）
- **双保险**：白名单精确匹配（无 glob）+ 每层路径名不在保护名单里才允许删
- **运行中拒绝**：`chrome_using_profile()` 进程级扫描 `/proc`，Chrome 正用该 profile 时直接拒绝执行

## 已验证

- 真删：581M → 56M（释放 525M），登录态目录体积不变
- `Cookies` / `Preferences` 的 **sha256 字节级一致**（清理前后完全相同）
- 清理后 `metaso` / `sensetime` 仍显示**已登录**
- `--disk-cache-size=65536` 被 Chrome 接受、headless 正常启动
- 单测 `tests/test_profile_cleanup.py`（5 个：白名单/干跑/真删/阈值/进程检测）
