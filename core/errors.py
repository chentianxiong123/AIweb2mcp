"""MCP 工具错误码契约：把核心异常映射成下游可读的稳定错误码。

下游 agent（Claude Code / Cursor 等）需要按**错误类型**决策（掉登录→提示扫码、
冷却→等待、改版→报修），而不是解析中文文本猜。这里定义：
  - ERROR_CODE_MAP：核心异常类型 → 稳定错误码
  - error_json()：统一的错误响应体
  - mcp_error_contract()：装饰器，把工具抛的异常转成结构化错误返回（不静默吞）

错误码是**对外契约**，一旦发布不改名（下游可能硬编码判断）；新增可以，改名不行。
"""
from __future__ import annotations

import functools
import json
from collections.abc import Awaitable, Callable

from core.driver import BundlerError, CaptchaError, LoginExpiredError, SelectorError, SessionLostError, UploadError
from core.task_gate import TaskGateError


class MCPError(RuntimeError):
    """带稳定错误码的 MCP 业务错误（软错误也走这里，统一出口）。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


#: 核心异常 → 稳定错误码。顺序无关（按类型匹配，子类也算命中）。
ERROR_CODE_MAP: dict[type[BaseException], str] = {
    LoginExpiredError: "NOT_LOGGED_IN",
    SessionLostError: "SESSION_LOST",
    CaptchaError: "CAPTCHA",
    SelectorError: "SELECTOR_MISS",
    UploadError: "UPLOAD_FAILED",
    BundlerError: "BUNDLE_FAILED",
    TaskGateError: "GATE_BUSY",
    TimeoutError: "TIMEOUT",
}


def _code_for(exc: BaseException) -> str:
    """按异常类型查稳定错误码；未知类型归 INTERNAL_ERROR。"""
    if isinstance(exc, MCPError):
        return exc.code
    for etype, code in ERROR_CODE_MAP.items():
        if isinstance(exc, etype):
            return code
    return "INTERNAL_ERROR"


def error_json(code: str, message: str) -> str:
    """结构化错误响应体（下游 parse 这个 JSON 拿 code 做分支）。"""
    return json.dumps({"error": code, "message": message}, ensure_ascii=False)


def mcp_error_contract(fn: Callable[..., Awaitable[str]]) -> Callable[..., Awaitable[str]]:
    """把工具抛的异常转成结构化错误返回（保持返回类型 str）。

    已知异常 → 稳定码；未知异常 → INTERNAL_ERROR（**保留原消息**，不静默吞——
    用户「失败要明确」的要求：错误仍然显式返回，只是多带一个稳定 code）。

    **同时落详细调用日志**（data/logs/mcp_calls.log）：每个工具调用记
    工具名 + 参数摘要 + 结果码 + 异常栈。排查 INTERNAL_ERROR 直接 grep 这里，
    不用复现。
    """
    import json
    import logging
    import traceback

    # 模块级 logger（lazy 初始化，避免 import 时建文件）
    logger = logging.getLogger(f"aiweb2mcp.mcp.{fn.__name__}")
    if not logger.handlers:  # 每个工具一个 handler，写同一文件
        from core.config import LOGS_DIR
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(LOGS_DIR / "mcp_calls.log", encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
        logger.addHandler(fh)
        logger.setLevel(logging.INFO)
        logger.propagate = False  # 不往 root 冒泡（避免刷屏控制台）

    def _args_digest(args, kwargs) -> str:
        """参数摘要：隐藏 ctx、token/prompt 截断，只留定位用信息。"""
        parts = []
        for a in args[1:]:  # 跳过 ctx
            if isinstance(a, str):
                parts.append(a[:40])
            else:
                parts.append(repr(a)[:40])
        for k, v in kwargs.items():
            if k in ("prompt", "token"):
                parts.append(f"{k}={str(v)[:30]}")
            else:
                parts.append(f"{k}={str(v)[:20]}")
        return " ".join(parts) or "(no args)"

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        digest = _args_digest(args, kwargs)
        try:
            result = await fn(*args, **kwargs)
            # 结果码：成功 / 错误 JSON
            code = "OK"
            if isinstance(result, str):
                s = result.strip()
                if s.startswith("{") and "\"error\"" in s[:40]:
                    try:
                        code = json.loads(s).get("error", "ERR")
                    except Exception:
                        code = "ERR"
            logger.info("CALL %s [%s] -> %s", fn.__name__, digest, code)
            return result
        except Exception as exc:  # noqa: BLE001 - 统一转错误码契约
            code = _code_for(exc)
            tb = traceback.format_exc()
            logger.error("EXC %s [%s] %s: %s\n%s", fn.__name__, digest,
                         type(exc).__name__, str(exc)[:200], tb)
            msg = str(exc) or exc.__class__.__name__
            return error_json(code, msg)

    return wrapper
