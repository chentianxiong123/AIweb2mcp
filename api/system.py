"""system 路由域（FastAPI APIRouter，路径与函数体由 ui_server 拆分而来，行为不变）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import ask
from core.config import (
    _save_settings,
    _settings,
    cache_dir,
    get_api_request_delay,
    get_archive_delay,
    get_browser,
    get_cache_dir_custom,
    get_cache_dir_mode,
    get_cdp_url,
    get_disk_cache_size_mb,
    get_headless,
    get_host,
    get_interval,
    get_ip_whitelist,
    get_language,
    get_max_log,
    get_mcp_auth,
    get_mode,
    get_notify,
    get_notify_flags,
    get_password,
    get_port,
    get_theme,
    get_timeout,
    get_typing,
    set_api_request_delay,
    set_archive_delay,
    set_browser,
    set_cache_dir_custom,
    set_cache_dir_mode,
    set_cdp_url,
    set_disk_cache_size_mb,
    set_headless,
    set_interval,
    set_ip_whitelist,
    set_language,
    set_max_log,
    set_mcp_auth,
    set_mode,
    set_notify,
    set_notify_flags,
    set_password,
    set_theme,
    set_timeout,
    set_typing,
)
from core.scheduler import scheduler

router = APIRouter()

AVAILABLE_BROWSERS = ["chrome", "msedge"]  # 系统浏览器（复用本机，不下载）


class BrowserReq(BaseModel):
    value: str


class SettingsReq(BaseModel):
    mode: str = ""
    cdp: str = ""
    min_interval: float | None = None
    max_interval: float | None = None
    timeout: float | None = None
    host: str = ""
    port: int | None = None
    notify: bool | None = None
    notify_flags: dict | None = None
    max_log: int | None = None
    theme: str = ""
    language: str = ""
    password: str | None = None
    mcp_auth: str | None = None
    ip_whitelist: str | None = None
    headless: bool | None = None
    # 运行节奏（2026-12-16 补：这些旋钮之前只能改 JSON，前端配不了）
    archive_page_delay_ms: int | None = None
    api_request_delay_ms: int | None = None
    typing_max_len: int | None = None
    typing_delay_min_ms: int | None = None
    typing_delay_max_ms: int | None = None
    # 浏览器缓存（2026-12-17：不黑盒，后台可配）
    disk_cache_size_mb: int | None = None
    cache_dir_mode: str = ""
    cache_dir_custom: str | None = None


@router.get("/api/browser")
def api_browser() -> dict:
    return {"current": get_browser(), "available": AVAILABLE_BROWSERS}


@router.post("/api/browser")
def api_set_browser(req: BrowserReq) -> dict:
    set_browser(req.value)
    return {"current": get_browser(), "available": AVAILABLE_BROWSERS}


@router.get("/api/settings")
def api_settings() -> dict:
    lo, hi = get_interval()
    typing_max_len, typing_min, typing_max = get_typing()
    return {
        "mode": get_mode(),
        "browser": get_browser(),
        "cdp": get_cdp_url(),
        "min_interval": lo,
        "max_interval": hi,
        "timeout": get_timeout(),
        "headless": get_headless(),
        "host": get_host(),
        "port": get_port(),
        "notify": get_notify(),
        "notify_flags": get_notify_flags(),
        "max_log": get_max_log(),
        "theme": get_theme(),
        "language": get_language(),
        "password_set": bool(get_password()),  # 不回传明文，只回传是否已设置
        "mcp_auth": get_mcp_auth(),
        "ip_whitelist": ",".join(get_ip_whitelist()),
        # 运行节奏（2026-12-16 补：之前只能改 JSON）
        "archive_page_delay_ms": get_archive_delay(),
        "api_request_delay_ms": get_api_request_delay(),
        "typing_max_len": typing_max_len,
        "typing_delay_min_ms": typing_min,
        "typing_delay_max_ms": typing_max,
        # 浏览器缓存（不黑盒，后台可配）
        "disk_cache_size_mb": get_disk_cache_size_mb(),
        "cache_dir_mode": get_cache_dir_mode(),
        "cache_dir_custom": get_cache_dir_custom(),
        "cache_dir_effective": str(cache_dir()),  # 实际生效路径（只读，供展示）
    }


@router.post("/api/settings")
def api_set_settings(req: SettingsReq) -> dict:
    prev_mode = get_cache_dir_mode()
    prev_custom = get_cache_dir_custom()
    if req.mode:
        set_mode(req.mode)
    if req.cdp != "":
        set_cdp_url(req.cdp)
    if req.min_interval is not None and req.max_interval is not None:
        set_interval(req.min_interval, req.max_interval)
    if req.timeout is not None:
        set_timeout(req.timeout)
    if req.headless is not None:
        set_headless(req.headless)
    if req.host:
        s = _settings()
        s["host"] = req.host
        _save_settings(s)
    if req.port is not None:
        s = _settings()
        s["port"] = int(req.port)
        _save_settings(s)
    if req.notify is not None:
        set_notify(req.notify)
    if req.notify_flags is not None:
        set_notify_flags(req.notify_flags)
    if req.max_log is not None:
        set_max_log(req.max_log)
    if req.theme:
        set_theme(req.theme)
    if req.language:
        set_language(req.language)
    if req.password is not None:
        set_password(req.password)
    if req.mcp_auth is not None:
        set_mcp_auth(req.mcp_auth)
    if req.ip_whitelist is not None:
        set_ip_whitelist(req.ip_whitelist)
    # 运行节奏（归档限速 + 打字节奏）
    if req.archive_page_delay_ms is not None:
        set_archive_delay(req.archive_page_delay_ms)
    if req.api_request_delay_ms is not None:
        set_api_request_delay(req.api_request_delay_ms)
    if (
        req.typing_max_len is not None
        or req.typing_delay_min_ms is not None
        or req.typing_delay_max_ms is not None
    ):
        cur_max_len, cur_min, cur_max = get_typing()
        set_typing(
            cur_max_len if req.typing_max_len is None else req.typing_max_len,
            cur_min if req.typing_delay_min_ms is None else req.typing_delay_min_ms,
            cur_max if req.typing_delay_max_ms is None else req.typing_delay_max_ms,
        )
    # 浏览器缓存（不黑盒）：先校验目标目录可解析（custom 空路径/ tmpfs 不可用 →
    # 明确报错且**不落盘**，避免把 settings 写坏成坏状态），再写。
    if req.disk_cache_size_mb is not None:
        set_disk_cache_size_mb(req.disk_cache_size_mb)
    if req.cache_dir_mode:
        # 先验证 mode 合法
        set_cache_dir_mode(req.cache_dir_mode)
    if req.cache_dir_custom is not None:
        set_cache_dir_custom(req.cache_dir_custom)
    if req.cache_dir_mode or req.cache_dir_custom is not None:
        try:
            _ = cache_dir()  # 解析失败会抛 RuntimeError
        except RuntimeError as e:
            # 回滚到改前的模式（避免残留坏状态）
            set_cache_dir_mode(prev_mode)
            set_cache_dir_custom(prev_custom)
            raise HTTPException(status_code=400, detail=str(e)) from e
    return api_settings()


@router.get("/api/scheduler/status")
def api_scheduler_status() -> dict:
    """调度运行态：冷却中平台 + 会话规模 + 队列忙闲。"""
    st = scheduler.status()
    # 补上各平台登录态（面板用）
    plats = {p["key"]: p for p in ask.list_llms()}
    cooling = {}
    for k, v in st["cooling"].items():
        cooling[k] = {"remain": v, "name": plats.get(k, {}).get("name", k)}
    return {"cooling": cooling, "sessions": st["sessions"]}


class TaskClearReq(BaseModel):
    mode: str = "filtered"  # all | filtered | before
    before: float = 0
    confirm: str = ""
    status: str = ""
    platform: str = ""
    q: str = ""
    since: float = 0
    until: float = 0
    client_name: str = ""
    consumer: str = ""
    model: str = ""
    min_duration_ms: int = 0


@router.post("/api/browser/stop")
async def api_browser_stop() -> dict:
    """关闭服务浏览器（用户要开登录窗口前先关它）。懒启动：下次用时自动再起。"""
    from core.hub import BrowserHub

    await BrowserHub.instance().close()
    return {"ok": True, "running": BrowserHub.instance().status()["running"]}


@router.get("/api/browser/status")
def api_browser_status() -> dict:
    """工作浏览器状态：是否在跑、模式、各平台页面 URL。"""
    from core.hub import BrowserHub

    return BrowserHub.instance().status()


@router.get("/api/gate/status")
def api_gate_status() -> dict:
    """全局任务闸门状态：idle / chat / archive / inspect。

    同一时间只允许一类任务（问答 / 归档 / 登录检测）——禁止两个一起用。
    """
    from core.task_gate import gate

    return gate.status()
