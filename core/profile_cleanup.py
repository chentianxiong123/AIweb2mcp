"""profile 缓存清理 —— 控制 Chrome profile 膨胀（只删"纯缓存"，绝不碰登录态）。

为什么需要（2026-12-17 实测）：
    profile 目录只涨不控 → 实测涨到 **599M**：
        Default/Cache        259M   ← 纯 HTTP 资源缓存
        Default/Code Cache  192M   ← 纯 JS 编译缓存
        optimization_guide…  43M   ← Chrome 内置模型
        component_crx_cache   21M   ← 组件包缓存
    这些与登录态**完全无关**（登录态在 Cookies / Local Storage / IndexedDB /
    Network / Sessions），网站 JS 也读不到（浏览器沙箱隔离），删了对指纹零影响。

安全边界（删错就掉登录态 → **按白名单，不按黑名单**）：
    ✅ 可删：Cache / Code Cache / GPUCache / DawnWebGPUCache / GraphiteDawnCache /
             Service Worker/{CacheStorage,ScriptCache} /
             optimization_guide_model_store / component_crx_cache /
             Safe Browsing / segmentation_platform / ShaderCache
    ❌ 绝不删：Cookies / Local Storage / IndexedDB / Storage / File System /
             Network / Sessions / Preferences / Login Data / Web Data /
             Extensions / Bookmarks / History（除非显式 --include-history）

两道保险：
    1. **白名单**：只有列在上面的相对路径才可能被删（逐个精确匹配，不做 glob）
    2. **运行中拒绝**：Chrome 正在用该 profile 时直接拒绝执行（进程级扫描，
       不只信 hub 状态）
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

# 可安全删除的缓存目录（相对 <profile>/Default）
SAFE_CACHE_DIRS = [
    "Cache",
    "Code Cache",
    "GPUCache",
    "DawnWebGPUCache",
    "GraphiteDawnCache",
    "Service Worker/CacheStorage",
    "Service Worker/ScriptCache",
]

# <profile> 根级可安全删除的目录
SAFE_ROOT_DIRS = [
    "optimization_guide_model_store",
    "component_crx_cache",
    "Safe Browsing",
    "segmentation_platform",
    "ShaderCache",
    "GraphiteDawnCache",
]

# 历史类（默认不动；显式要求才清——不影响登录态但站点会看到"无历史"）
HISTORY_DIRS = [
    "History",
    "Favicons",
    "Favicons-journal",
    "Top Sites",
    "Visited Links",
    "Shortcuts",
]

# 出现即代表"登录态相关"，任何情况下都不删（双保险自检用）
PROTECTED_NAMES = {
    "Cookies", "Cookies-journal", "Local Storage", "IndexedDB", "Storage",
    "File System", "Network", "Sessions", "Preferences", "Login Data",
    "Web Data", "Extensions", "Bookmarks", "History", "Affiliation Database",
}


def dir_size(p: Path) -> int:
    """目录占用（字节）；不存在返回 0。"""
    if not p.exists():
        return 0
    if p.is_file():
        try:
            return p.stat().st_size
        except OSError:
            return 0
    total = 0
    for root, _dirs, files in os.walk(p, onerror=lambda _e: None):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return total


def human(n: int) -> str:
    x = float(n)
    for unit in ("B", "K", "M", "G"):
        if x < 1024:
            return f"{x:.0f}{unit}"
        x /= 1024
    return f"{x:.1f}T"


def chrome_using_profile(profile: Path) -> list[int]:
    """扫描 /proc 找正在用该 profile 的 Chrome 进程（PID 列表）。"""
    pids: list[int] = []
    target = str(profile.resolve())
    me = os.getpid()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == me:
            continue
        try:
            cmd = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if "chrome" in cmd.lower() and target in cmd:
            pids.append(pid)
    return pids


def collect(profile: Path, include_history: bool = False) -> list[tuple[Path, str]]:
    """返回 [(路径, 分类)]——白名单内且真实存在的项。"""
    items: list[tuple[Path, str]] = []
    default = profile / "Default"
    for rel in SAFE_CACHE_DIRS:
        p = default / rel
        if p.exists():
            items.append((p, "cache"))
    for rel in SAFE_ROOT_DIRS:
        p = profile / rel
        if p.exists():
            items.append((p, "cache"))
    if include_history:
        for rel in HISTORY_DIRS:
            p = default / rel
            if p.exists():
                items.append((p, "history"))
    return items


def clean_cache(
    profile: Path,
    *,
    apply: bool = False,
    include_history: bool = False,
    skip_if_running: bool = True,
) -> dict:
    """清理 profile 缓存。

    apply=False → 只报告（干跑）。
    返回 {"profile", "applied", "before", "after", "freed", "items", "skipped"}。
    """
    profile = Path(profile)
    before = dir_size(profile)
    items = collect(profile, include_history)
    freed = 0
    detail: list[dict] = []
    skipped = None

    if apply and skip_if_running:
        pids = chrome_using_profile(profile)
        if pids:
            return {
                "profile": str(profile), "applied": False, "before": before, "after": before,
                "freed": 0, "items": [],
                "skipped": f"Chrome 正在使用该 profile（PID {pids}），删缓存会损坏 profile，先停浏览器",
            }

    for p, kind in items:
        rel = p.relative_to(profile)
        # 双保险：路径必须在 profile 内，且**任何一层**目录名不得在保护名单里
        # （白名单项的每一层都已人工确认是纯缓存，故这里只会拦下意外项）
        assert str(p.resolve()).startswith(str(profile.resolve()))
        protected = PROTECTED_NAMES - ({"History"} if kind == "history" else set())
        if any(part in protected for part in rel.parts):
            detail.append({"path": str(rel), "kind": kind, "freed": 0, "deleted": False, "error": "保护名单，跳过"})
            continue
        size = dir_size(p)
        if not apply:
            detail.append({"path": str(rel), "kind": kind, "freed": size, "deleted": False})
            continue
        try:
            shutil.rmtree(p)
            freed += size
            detail.append({"path": str(rel), "kind": kind, "freed": size, "deleted": True})
        except OSError as e:
            detail.append({"path": str(rel), "kind": kind, "freed": 0, "deleted": False, "error": str(e)})

    after = dir_size(profile) if apply else before - sum(d["freed"] for d in detail)
    return {
        "profile": str(profile), "applied": apply, "before": before, "after": after,
        "freed": before - after, "items": detail, "skipped": skipped,
    }


def maybe_clean(profile: Path, threshold_mb: int = 256) -> dict | None:
    """浏览器启动前调用：缓存超阈值才清（省启动时间）。失败不抛——绝不因此挡住浏览器。"""
    try:
        if dir_size(profile) < threshold_mb * 1024 * 1024:
            return None
        return clean_cache(profile, apply=True)
    except Exception:
        return None
