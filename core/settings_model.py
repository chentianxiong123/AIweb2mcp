"""全局设置的类型契约层：字段即类型，校验由 Pydantic 做（替代手写校验）。

规范：
- Settings 是 data/settings.json 的唯一模式定义；字段默认值 = 历史
  DEFAULT_SETTINGS（行为不变）。非法值（浏览器/模式/主题枚举外、超时
  过小、日志条数过小）在构造/赋值时由 Pydantic 明确抛 ValidationError，
  不再靠各 set_* 函数手写 if 判断（失败必须明确报错）。
- 本层只定义模型与纯校验，不做 IO：读写走 core.store，业务门面
  （get_*/set_*）在 core.config，二者分离避免循环依赖。
- 新增设置字段只改这里（加一行字段），config 门面自动可读。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

BrowserName = Literal["chrome", "msedge", "chromium"]
RunMode = Literal["persistent", "cdp"]
Theme = Literal["light", "dark", "system"]
Language = Literal["zh-CN", "en"]
McpAuth = Literal["off", "on"]


class Settings(BaseModel):
    """data/settings.json 的完整模式（默认 = 历史 DEFAULT_SETTINGS）。"""

    # 服务监听（改后需重启服务生效；命令行参数优先）
    host: str = "127.0.0.1"
    port: int = 8789
    # 浏览器
    browser: BrowserName = "chrome"
    headless: bool = False
    mode: RunMode = "persistent"
    connect_cdp: str = ""
    # 行为（提问间隔/超时）
    min_interval: float = 5.0
    max_interval: float = 15.0
    timeout: float = Field(default=180.0, ge=10.0)
    # 系统通知（细分：验证码必须人工处理，成功/失败可静音）
    notify: bool = True
    notify_captcha: bool = True
    notify_success: bool = False
    notify_failure: bool = True
    max_log: int = Field(default=10000, ge=100)
    idle_token_ttl: float = Field(default=1.0, ge=0.0)
    # 鉴权
    password: str = ""
    mcp_auth: McpAuth = "off"
    ip_whitelist: str = ""
    # 界面（前端即时生效）
    theme: Theme = "system"
    language: Language = "zh-CN"
