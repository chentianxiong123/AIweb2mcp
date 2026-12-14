"""平台驱动注册表（供应商无关的抽象边界）。

「驱动」= 一个平台网页交互的最小实现，接口对齐 AsyncWebDriver：
  new_chat / set_model / send / resume / goto_session / current_cid / wait_answer / pick_input

主流程（async_ask）只通过 get_driver(platform) 拿驱动类，不 import 具体驱动，
所以加新供应商**不用改主流程**。调度 / 会话 / 用量日志 / MCP 工具也都是平台参数化
（platform 是参数），全部自动复用。

新供应商接入只需 3 步：
  1. 实现驱动接口（可参考 core/async_driver.py 的 AsyncWebDriver）
  2. register_platform("<平台key>", 驱动类, 适配器工厂) —— core.platforms 唯一注册入口
  3. 在 platforms_data.json 加配置（URL / 登录 / 模型 / 思考区 / 来源区）
之后下游握手时选它即可（list_web_llms 会列出来），webchat 自动生效。

本模块仅为历史兼容转发层，真实注册表在 core.platforms。
"""

from __future__ import annotations

from core.platforms import get_driver, register_platform


def register(platform: str, driver_cls: type) -> None:
    """兼容旧入口：转发到 core.platforms.register_platform（无归档工厂）。"""
    register_platform(platform, driver_cls)


__all__ = ["get_driver", "register", "register_platform"]
