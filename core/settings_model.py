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
    # 打字拟人：阈值内逐字手打、超过粘贴（0=全粘贴）。间隔下限/上限（毫秒），
    # 每次按键在本区间均匀抖动 + 偶发停顿，不用匀速（匀速最假，见契约打字条）。
    typing_max_len: int = Field(default=15, ge=4, le=200)
    typing_delay_min_ms: int = Field(default=45, ge=5, le=2000)
    typing_delay_max_ms: int = Field(default=180, ge=5, le=5000)
    # 归档慢速：每个会话提取之间的固定间隔（毫秒）。参考项目 1200ms；
    # 数据巨多/怕风控时调大（绝不并发打，单归档串行 + 此间隔）。
    archive_page_delay_ms: int = Field(default=1500, ge=0, le=30000)
    # 归档 API 版每请求限速：每个 API 请求之间的固定间隔（毫秒）。
    # API 版（metaso/qwen/kimi/wenxin 等）列表+详情连续 fetch 无间隔——
    # 太快易风控；DOM 版（点击/滚动/渲染）本来就慢，不加。0=关闭。
    api_request_delay_ms: int = Field(default=1000, ge=0, le=30000)
    # 系统通知（细分：验证码必须人工处理，成功/失败可静音）
    notify: bool = True
    notify_captcha: bool = True
    notify_success: bool = False
    notify_failure: bool = True
    max_log: int = Field(default=10000, ge=100)
    idle_token_ttl: float = Field(default=1.0, ge=0.0)
    # 浏览器缓存（2026-12-17：不黑盒，后台可配）
    # --disk-cache-size：HTTP/Code Cache 磁盘缓存上限（MB；0=不限制）。
    # 默认 64MB——聊天类站点足够；缓存独立目录（cache_dir_mode）后上限防其无限长。
    disk_cache_size_mb: int = Field(default=64, ge=0, le=10240)
    # --disk-cache-dir 位置策略：auto=tmpfs优先/磁盘回退；tmpfs=/dev/shm；
    # disk=data/profiles/cache；custom=用 cache_dir_custom 路径。
    cache_dir_mode: Literal["auto", "tmpfs", "disk", "custom"] = "auto"
    # cache_dir_mode=custom 时的缓存目录（绝对路径）
    cache_dir_custom: str = ""
    # 鉴权
    password: str = ""
    mcp_auth: McpAuth = "off"
    ip_whitelist: str = ""
    # 界面（前端即时生效）
    theme: Theme = "system"
    language: Language = "zh-CN"
