"""共享异常类 + 浏览器交互常量。

平台驱动本身在 `core/async_driver.py`（AsyncWebDriver / SenseTimeDriver）。
这里只放**多处共用**的东西：
- 异常类：SelectorError / LoginExpiredError / SessionLostError / CaptchaError
- 交互常量：TYPING_* / STABLE_ROUNDS / FALLBACK_STABLE / CAPTCHA_*
- 全局 input 锁：CDP 鼠标是浏览器级全局状态，跨平台并发只允许一把
"""

from __future__ import annotations

import threading


class SelectorError(RuntimeError):
    """配了选择器但抓不到——明确报错，不静默返回空。"""


class LoginExpiredError(RuntimeError):
    """上游登录态失效——明确报错，不静默超时。"""


class SessionLostError(RuntimeError):
    """token 绑定的上游会话已失效（被用户删/过期）——明确报错，不静默 new_chat 丢上下文。"""


class UploadError(RuntimeError):
    """文件上传失败——明确报错，不静默跳过（用户「失败要明确」）。"""


class BundlerError(RuntimeError):
    """源码打包失败（base64 解码/目录穿越/超限/重复名）——明确报错，不静默。"""


# 打字参数已归一到 core.settings_model.Settings（typing_max_len/typing_delay_*，
# get_typing() 读取；旧常量 TYPING_MAX_LEN/TYPING_DELAY 已废弃，勿用匀速打字）。
STABLE_ROUNDS = 3  # 生成信号消失后需连续稳定轮数（1 轮会截断流式正文）
FALLBACK_STABLE = 6  # 从未观测到生成信号时的稳定轮数（12s 兜底）
CAPTCHA_SELECTORS = (
    'iframe[src*="captcha" i]',
    'iframe[src*="verify" i]',
    'iframe[src*="geetest" i]',
    '[class*="captcha" i]',
    "text=安全验证",
    "text=拖动滑块",
    "text=请完成验证",
)
CAPTCHA_WAIT = 60  # 检测到验证码后额外等待秒数（供人工处理）

# 全局 input 锁：CDP 鼠标是浏览器级全局状态（详见 _human_click 注释）
_input_lock = threading.Lock()


class CaptchaError(RuntimeError):
    """检测到安全验证（headless 下无法人工通过）。"""
