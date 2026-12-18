"""浏览器启动的唯一规格层：所有 launch_persistent_context 只准读这里。

规范（全仓唯一入口，禁止各处自拼 args）：
- 启动参数（反自动化 + 窗口尺寸）统一由 BROWSER_ARGS 定义；
- viewport / 窗口尺寸统一由 VIEWPORT / WINDOW_SIZE 定义，禁止在各调用点
  猜像素或写死坐标期望不同机器视口；
- persistent_context_kwargs() 是唯一的 kwargs 工厂：sync / async、
  hub / archive / login 三条路径全部经它，channel()/headless 由调用方按
  场景传入，不在此物理层决定登录态语义。

为什么单独成模块而不是塞进 browser.py：browser.py 还管同步会话单例与
通知；启动规格是纯数据+纯函数，无跨模块状态，独立一份谁都能 import、
不会循环依赖（hub/archive/login_worker 以前各写一份正是为此）。
"""

from __future__ import annotations

from core.config import cache_dir, get_disk_cache_size_mb

# 窗口与视口的唯一定义：与本机屏幕（1280x720, avail 676）对齐，
# 避开历史实测的 inner>outer 错位（1422x800 vs 1256x533）。
WINDOW_SIZE = "1280,720"
VIEWPORT = {"width": 1280, "height": 720}

# 额外启动参数（降低自动化特征 + 固定窗口尺寸）。
# ⚠️ 顺序与内容是全仓契约：新增参数只改这里，禁止在调用点 append。
BROWSER_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--no-first-run",
    "--no-default-browser-check",
    f"--window-size={WINDOW_SIZE}",
    "--start-maximized",
]


def persistent_context_kwargs(
    *,
    user_data_dir: str,
    channel: str | None,
    headless: bool,
    extra_args: tuple[str, ...] = (),
) -> dict:
    """唯一的 launch_persistent_context kwargs 工厂。

    调用方只许传场景差异（目录/channel/headless/确有必要的额外参数），
    窗口尺寸、viewport、基础 args 全部由本工厂统一给出。
    """
    # 独立缓存目录 + 上限：HTTP Cache + Code Cache 物理移出登录态 profile（--disk-cache-dir）。
    # 官方参数，纯配置；缓存写到这里（默认 tmpfs，重启自清；fallback 磁盘 gitignored）。
    # 这不是删缓存——是让缓存**根本写不到 profile**（实测：Default/Cache、Code Cache 均归 0）。
    # 大小/位置**后台可配，非黑盒**：disk_cache_size_mb / cache_dir_mode / cache_dir_custom。
    # CDP 模式不走这里（连的是用户真浏览器，不动其 profile）。
    cache_args: list[str] = []
    size_mb = get_disk_cache_size_mb()
    if size_mb > 0:
        cache_args.append(f"--disk-cache-size={size_mb * 1024}")  # Chromium 单位 KB
    cache_args.append(f"--disk-cache-dir={cache_dir()}")
    return {
        "user_data_dir": user_data_dir,
        "channel": channel,
        "headless": headless,
        "viewport": dict(VIEWPORT),
        "args": [*BROWSER_ARGS, *cache_args, *extra_args],
    }
