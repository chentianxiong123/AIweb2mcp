"""平台启停开关 + 登录态/模式列表（供管理台展示与调度过滤）。"""

from __future__ import annotations

from core.config import load_providers
from core.state_store import STATE_FILE, load_state, save_state  # noqa: F401  (STATE_FILE 兼容导出)
from core.state_store import set_enabled as _store_set_enabled


def _state() -> dict:
    return load_state()


def _save(s: dict) -> None:
    save_state(s)


def list_llms() -> list[dict]:
    """全部平台 + 登录态 + 验证态 + 启停开关 + 支持的模式。"""
    s = _state()
    out = []
    for k, p in load_providers().items():
        out.append(
            {
                "key": k,
                "name": p.name,
                "url": p.url,
                "logged_in": bool(s["login"].get(k)),
                "enabled": bool(s["enabled"].get(k, True)),  # 默认全开
                "models": list((p.models or {}).get("list") or []),
            }
        )
    return out


def set_enabled(platform: str, on: bool) -> dict:
    """供应商启停开关（不参与调度=关）。"""
    _store_set_enabled(platform, on)
    return {"platform": platform, "enabled": bool(on)}


def _enabled_map() -> dict[str, bool]:
    """供应商启停：启停开关(默认开) 且 已登录 的平台参与轮换。"""
    s = _state()
    return {k: bool(s["enabled"].get(k, True) and s["login"].get(k)) for k in load_providers()}
