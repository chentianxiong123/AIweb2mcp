"""平台运行态的唯一读写入口：data/state.json（login/enabled 映射）。

背景：历史上 hub.py 与 ask.py 各维护一份 _state() 读同一文件，改一处
漏一处。现统一：读/写只走本模块；文件缺失/损坏 → 空默认
（登录态与启停是展示信息，损坏回退默认不抛是明确业务语义，其余读写失败抛出）。

结构：{"login": {platform: bool}, "enabled": {platform: bool}}
"""

from __future__ import annotations

from core.store import DATA_DIR, read_json, write_json

STATE_FILE = DATA_DIR / "state.json"

_DEFAULT: dict = {"login": {}, "enabled": {}}


def load_state() -> dict:
    """读运行态（文件缺失/损坏回退默认空态）。"""
    try:
        return {**_DEFAULT, **read_json(STATE_FILE)}
    except Exception:
        return dict(_DEFAULT)


def save_state(state: dict) -> None:
    """写运行态（原子写走 core.store）。"""
    write_json(STATE_FILE, state)


def is_enabled(platform: str, *, default: bool) -> bool:
    """某平台启停（default=无记录时的默认：hub 用 False、列表展示用 True）。"""
    return bool(load_state().get("enabled", {}).get(platform, default))


def set_enabled(platform: str, on: bool) -> None:
    """写启停开关一条。"""
    state = load_state()
    state.setdefault("enabled", {})
    state["enabled"][platform] = bool(on)
    save_state(state)
