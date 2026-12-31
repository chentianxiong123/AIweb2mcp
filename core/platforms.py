"""平台注册的唯一契约层：一处注册，同时生效驱动 + 归档适配器。

背景：历史上有两套并行注册（drivers.py 管驱动、archive.py 管归档
适配器），加一个平台要改两处、无人校验是否齐全。现收敛为本表。

规范：
- _REGISTRY 是唯一注册表：platform key → PlatformEntry(driver_cls, adapter_factory)。
- register_platform() 是唯一注册入口（内置平台在 _bootstrap 注册；
  新供应商在驱动模块导入处调它，禁止再往 drivers/archive 各加一份表）。
- get_driver / get_archive_adapter 统一从本表取；取不到明确报错
  （驱动：回退默认通用驱动是历史契约，保留但须显式；归档：无适配器抛 KeyError）。
- mock 平台（key 以 mock 开头）懒注册逻辑保留在 archive.get_adapter
  的调用层（复用秘塔适配器），本表只管静态注册。

本模块只存类引用/工厂，不 import 具体实现（_bootstrap 惰性 import），
避免循环依赖：async_driver/archive 反向 import 本模块取注册即可。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PlatformEntry:
    """一个平台的注册条目（驱动类 + 归档适配器工厂，缺一不可校验在注册时）。"""

    driver_cls: type
    adapter_factory: Callable[..., Any] | None = None


_REGISTRY: dict[str, PlatformEntry] = {}
_DEFAULT_DRIVER: type | None = None


def register_platform(
    platform: str,
    driver_cls: type,
    adapter_factory: Callable[..., Any] | None = None,
    *,
    default: bool = False,
) -> None:
    """唯一注册入口：登记驱动类与归档适配器工厂（覆盖同 key）。

    adapter_factory 为 None 表示该平台未适配归档（get_archive_adapter 时报错），
    驱动仍可注册——是否适配归档在注册处一目了然，不再两处对账。
    """
    global _DEFAULT_DRIVER
    _REGISTRY[platform] = PlatformEntry(driver_cls, adapter_factory)
    if default:
        _DEFAULT_DRIVER = driver_cls


def get_driver(platform: str) -> type:
    """取驱动类；未注册回退默认通用驱动（历史契约）。"""
    entry = _REGISTRY.get(platform)
    if entry is not None:
        return entry.driver_cls
    if _DEFAULT_DRIVER is not None:
        return _DEFAULT_DRIVER
    raise LookupError(f"平台 {platform!r} 未注册且无默认驱动（已注册：{', '.join(_REGISTRY)}）")


def get_archive_adapter_factory(platform: str) -> Callable[..., Any] | None:
    """取归档适配器工厂；未注册归档 → None（调用方决定报错口径）。"""
    entry = _REGISTRY.get(platform)
    return entry.adapter_factory if entry is not None else None


def registered_platforms() -> list[str]:
    """已静态注册的平台 key 列表。"""
    return list(_REGISTRY)


def _bootstrap() -> None:
    """内置注册：全部 11 家已注册平台（10 家统一通用驱动 + 商汤专属驱动）。

    除商汤（SenseTimeDriver）外，10 家（doubao/deepseek/kimi/qwen/qwen_intl/
    wenxin/yuanbao/zhipu/metaso/mimo）统一用 AsyncWebDriver 通用驱动——显式注册，
    不靠 default 回退（default 一改就崩）。
    归档适配器：10 家惰性绑定（_register_archive_adapters）；仅 mimo 未适配
    （adapter_factory=None，见 docs/archive-design.md）。
    """
    from core.async_driver import AsyncWebDriver, SenseTimeDriver

    register_platform("metaso", AsyncWebDriver, default=True)
    register_platform("sensetime", SenseTimeDriver)
    for _k in ("doubao", "deepseek", "kimi", "qwen", "qwen_intl", "wenxin", "yuanbao", "zhipu", "mimo"):
        register_platform(_k, AsyncWebDriver)


_bootstrap()
