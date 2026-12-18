"""browser_spec 缓存隔离契约测试。

锁死 2026-12-17 的决策：缓存**不写进登录态 profile**，而是用官方参数
--disk-cache-dir 物理移出（实测 Default/Cache、Code Cache 均归 0）。
禁止退回"删缓存/清 profile"的刷盘方案。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import config as config_mod
from core.browser_spec import persistent_context_kwargs


@pytest.fixture
def settings_backup():
    """测试前后恢复 settings（避免污染真实 data/settings.json）。"""
    orig = config_mod._settings().copy()
    yield
    config_mod._save_settings(orig)


def test_disk_cache_dir_injected() -> None:
    """persistent_context_kwargs 必须带 --disk-cache-dir（官方参数，非删缓存）。"""
    kw = persistent_context_kwargs(user_data_dir="/tmp/x", channel=None, headless=True)
    cache_args = [a for a in kw["args"] if a.startswith("--disk-cache-dir=")]
    assert len(cache_args) == 1, f"必须有且仅一个 --disk-cache-dir：{kw['args']}"
    path = cache_args[0].split("=", 1)[1]
    assert path and not path.startswith("/tmp/x"), "缓存目录不得指向登录态 profile"


def test_cache_dir_not_in_profile() -> None:
    """--disk-cache-dir 的目标绝不等于 user_data_dir（缓存不得写进登录态 profile）。"""
    kw = persistent_context_kwargs(user_data_dir="/tmp/profile", channel=None, headless=True)
    cache = next(a.split("=", 1)[1] for a in kw["args"] if a.startswith("--disk-cache-dir="))
    assert Path(cache).resolve() != Path("/tmp/profile").resolve()


def test_disk_cache_size_present() -> None:
    """--disk-cache-size 限制独立缓存上限（防独立目录无限长）。"""
    kw = persistent_context_kwargs(user_data_dir="/tmp/x", channel=None, headless=True)
    assert any(a.startswith("--disk-cache-size=") for a in kw["args"])


def test_no_profile_cleanup_import() -> None:
    """禁止浏览器启动路径 import 任何"删 profile 缓存"模块（刷盘方案已废弃）。"""
    import core.browser_spec as bs

    src = Path(bs.__file__).read_text()
    assert "profile_cleanup" not in src, "browser_spec 不得引用已废弃的 profile_cleanup（刷盘方案）"
    assert "maybe_clean" not in src


# ---- 后台可配（非黑盒）契约 ----


def test_disk_cache_size_configurable(settings_backup) -> None:
    """disk_cache_size_mb=0 → 不发 --disk-cache-size（不限制）；改值 → 换算 KB 正确。"""
    config_mod.set_disk_cache_size_mb(0)
    kw = persistent_context_kwargs(user_data_dir="/tmp/x", channel=None, headless=True)
    assert not any(a.startswith("--disk-cache-size=") for a in kw["args"]), "0=不限制，不应发参数"
    config_mod.set_disk_cache_size_mb(128)
    kw = persistent_context_kwargs(user_data_dir="/tmp/x", channel=None, headless=True)
    assert "--disk-cache-size=131072" in kw["args"]  # 128MB=131072KB


def test_cache_dir_mode_configurable(settings_backup) -> None:
    """cache_dir_mode=disk → 用 data/profiles/cache；custom → 用自定义路径。"""
    config_mod.set_cache_dir_mode("disk")
    assert str(config_mod.cache_dir()).endswith("profiles/cache")
    config_mod.set_cache_dir_mode("custom")
    config_mod.set_cache_dir_custom("/tmp/mycache")
    assert str(config_mod.cache_dir()) == "/tmp/mycache"
    kw = persistent_context_kwargs(user_data_dir="/tmp/x", channel=None, headless=True)
    assert "--disk-cache-dir=/tmp/mycache" in kw["args"]


def test_cache_dir_mode_custom_requires_path(settings_backup) -> None:
    """custom 但路径为空 → 明确报错（不静默回退）。"""
    config_mod.set_cache_dir_mode("custom")
    config_mod.set_cache_dir_custom("")
    with pytest.raises(RuntimeError, match="cache_dir_custom"):
        config_mod.cache_dir()
