"""全仓唯一的等待原语：页面等待一律走这里，禁止散落固定毫秒猜时间。

规范（与 docs/event-driven-wait.md 的事件驱动契约一致）：
- wait_until(predicate, timeout, ...) —— 通用事件驱动等待：反复调用异步
  谓词直到为真；谓词抛异常视为「尚未就绪」继续等（页面抖动是常态），
  超时明确抛 TimeoutError 并带上标签（stage），不静默、不用兜底假就绪。
- poll_delay 是轮询间隔的唯一定义（0.5s）；短时渲染过渡（点击后等
  下拉/浮层动画）用 settle(ms)——这不是「猜业务完成」，是 UI 过渡，
  且必须经本模块命名（settle），禁止各处写裸 wait_for_timeout(数字)。
- 真实业务完成（回答落库、附件完成态、登录态）只许用 wait_until +
  具体谓词（wait_for_selector / wait_for_function），禁止固定 sleep。

本模块纯 async 函数，无状态；page 用 Any 鸭子类型（Playwright Page），
不 import core 任何业务模块，避免循环依赖。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any

# 轮询间隔唯一定义（秒）：各处不再自创 0.2/0.5/1.0 等散值。
POLL_DELAY = 0.5


async def wait_until(
    predicate: Callable[[], Awaitable[bool]],
    *,
    timeout: float = 30.0,
    stage: str = "",
    poll_delay: float = POLL_DELAY,
) -> None:
    """等条件成立（事件驱动）。超时抛 TimeoutError（带 stage 标签）。

    predicate 抛异常 = 尚未就绪（页面切换中 DOM 不稳），继续等；
    这不是兜底吞错——超时仍明确抛，谓词的真错误会以 TimeoutError 形式上报。
    """
    deadline = time.monotonic() + timeout
    while True:
        try:
            if await predicate():
                return
        except Exception:
            pass
        if time.monotonic() >= deadline:
            raise TimeoutError(f"等待超时（{stage or '未命名等待'}，{timeout:.0f}s）")
        await asyncio.sleep(poll_delay)


async def settle(page: Any, ms: int) -> None:
    """UI 过渡等待（点击后动画/浮层渲染）的唯一入口。

    注意边界：只许用于「等渲染过渡」，不许用于等业务完成——业务完成
    必须用 wait_until 的具体谓词。ms 由调用方按实测过渡时长给出。
    """
    await page.wait_for_timeout(ms)
