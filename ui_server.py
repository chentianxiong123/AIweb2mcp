"""自建 Web 后台 —— AIweb2mcp 控制台（网页版 LLM → MCP 控制面）。

基于 WebLLMRelay 核心层（webllmrelay 包）重建的简洁 UI，自己控制：

- 查看平台（列表 / 登录态 / 已验证 / 可用浏览器）
- 登录平台（起 login_worker 弹「系统 Chrome」登录窗口，人工登录）
- 检测登录态 / 测试调用（复用核心层 providers）
- 切换浏览器（chrome / msedge，均复用本机不下载）

用法：
    python ui_server.py                 # 默认 0.0.0.0:8789
    python ui_server.py --port 8789     # 单端口：/mcp 给 MCP 下游，/ 给管理台
"""

from __future__ import annotations

import argparse
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from core.config import (
    get_host,
    get_mcp_auth,
    get_password,
    get_port,
)
from core.mcp import mcp as mcp_server
from core.task_gate import TaskGateError

app = FastAPI(title="AIweb2mcp 控制台")

# 单端口双功能：/mcp 给 MCP 下游（跨机可用），其余给管理台
# 避免多开端口（8787/8788/8789 会撞），MCP 与 UI 共享同一进程/hub/会话
_mcp_app = mcp_server.streamable_http_app(streamable_http_path="/", stateless_http=False)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    # MCP session manager 的 task group 靠 lifespan 初始化（mount 子 app 不会自动跑）
    async with _mcp_app.router.lifespan_context(_mcp_app):
        # profile：Chrome 直接跑在唯一目录，登录态也在里头（无种子/副本/软链）
        from core.config import profile_dir

        print(f"[profile] 使用 profile: {profile_dir()}（Chrome 直接读写）", flush=True)
        yield
        # 服务关闭无需清理（没有用完即删的副本）
        print("[profile] 服务关闭。", flush=True)


app = FastAPI(title="AIweb2mcp 控制台", lifespan=_lifespan)
app.mount("/mcp", _mcp_app, name="mcp")


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    """访问密码：settings.password 非空时，/api/* 和 /mcp/* 需 Bearer 密码。

    静态资源（/assets/*、/）和 /api/login 放行，否则页面都打不开。
    """

    password = get_password()
    mcp_auth = get_mcp_auth()
    path = request.url.path
    # /api/*：password 非空即需 Bearer（原逻辑）
    need_api = bool(password) and path.startswith("/api/") and path != "/api/login"
    # /mcp/*：需 password 非空 **且** 面板开了 mcp_auth（默认 off 不鉴权，方便本机/pi 直接连）
    need_mcp = bool(password) and mcp_auth == "on" and path.startswith("/mcp/")
    if need_api or need_mcp:
        auth = request.headers.get("authorization", "")
        supplied = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if supplied != password:
            return JSONResponse({"error": "需要访问密码（Authorization: Bearer <password>）"}, status_code=401)
    return await call_next(request)


@app.middleware("http")
async def log_mcp_session(request: Request, call_next):
    """记录 MCP 请求的 session-id + token。

    用途：确认客户端多个对话窗口是否各自独立 initialize（session-id 各不同）。
    这决定能否用 (token, session-id) 双层键隔离对话；若所有窗口共享一个
    session-id，就隔离不了。
    """
    if request.url.path.startswith("/mcp"):
        sid = request.headers.get("mcp-session-id", "-")
        auth = request.headers.get("authorization", "-")
        name = request.headers.get("x-consumer", "-")
        print(
            f"[mcp] {request.method} {request.url.path} session={sid} token={auth[:24]} name={name}",
            flush=True,
        )
    return await call_next(request)


# 前端：优先托管 React 构建产物（web/dist），存在则 SPA；否则回退内置 HTML
from api.static import WEB_DIST  # noqa: E402  (路径唯一定义在 api.static)

_web_assets = WEB_DIST / "assets"
if _web_assets.exists():
    app.mount("/assets", StaticFiles(directory=str(_web_assets)), name="assets")

# ---------------------------------------------------------------------------
# 模型
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------


@app.exception_handler(TaskGateError)
async def _gate_error_handler(request: Request, exc: TaskGateError) -> JSONResponse:
    """闸门冲突统一返回 409 + 明确原因（不落到 500）。"""
    return JSONResponse({"detail": str(exc)}, status_code=409)


# 路由按域拆分（api/ 包）：各域文件只含本域 Router，行为与拆分前一致
from api import archive as _archive_routes  # noqa: E402
from api import login as _login_routes  # noqa: E402
from api import platforms as _platform_routes  # noqa: E402
from api import sessions as _session_routes  # noqa: E402
from api import state as _state_routes  # noqa: E402
from api import static as _static_routes  # noqa: E402
from api import system as _system_routes  # noqa: E402
from api import tasks as _task_routes  # noqa: E402

app.include_router(_archive_routes.router)
app.include_router(_login_routes.router)
app.include_router(_platform_routes.router)
app.include_router(_session_routes.router)
app.include_router(_state_routes.router)
app.include_router(_system_routes.router)
app.include_router(_task_routes.router)
# static 域（含 SPA catch-all）必须最后挂：catch-all 会抢匹配，先挂会吞掉其余域
app.include_router(_static_routes.router)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="AIweb2mcp 控制台")
    parser.add_argument("--host", default=None, help="监听地址（默认读 settings.host）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认读 settings.port）")
    args = parser.parse_args()
    host = args.host or get_host()
    port = args.port or get_port()
    print(f"[AIweb2mcp] 监听 http://{host}:{port}  (mcp: /mcp/)", flush=True)
    uvicorn.run(app, host=host, port=port)


if __name__ == "__main__":
    main()
