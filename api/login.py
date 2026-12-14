"""login 路由域（FastAPI APIRouter，路径与函数体由 ui_server 拆分而来，行为不变）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from core import ask, login
from core.config import (
    get_password,
    get_provider,
    load_providers,
)
from core.login_gate import login_active
from core.task_gate import TaskGateError

router = APIRouter()


@router.post("/api/login", response_model=None)
def api_login(req: dict) -> dict | JSONResponse:
    """校验密码；成功返回 ok，前端存 localStorage。"""

    password = get_password()
    if not password or req.get("password") == password:
        return {"ok": True}
    return JSONResponse({"ok": False}, status_code=401)


@router.post("/api/login/start")
def api_login_start(key: str, mode: str = "login") -> dict:
    """起 login_worker 子进程，弹「系统 Chrome」登录窗口。

    服务浏览器活着 → 409 拒绝：两个 Chrome 抢同一个 profile 会互杀。
    用户须先关服务浏览器（面板上的「关闭浏览器」按钮）。
    """
    from core.hub import BrowserHub

    st = BrowserHub.instance().status()
    if st["running"]:
        raise HTTPException(
            status_code=409,
            detail="服务浏览器正在运行，禁止开登录窗口（两者用同一个 profile，会互杀）。"
            "请先在面板右上角点「关闭浏览器」。",
        )
    if login_active():
        raise HTTPException(status_code=409, detail="登录窗口已开着。")
    return login.start_login(key, mode)


@router.post("/api/login/check")
async def api_login_check(key: str) -> dict:
    """登录态检测（inspect 类任务）。

    改走 hub（复用常驻浏览器 + 独立辅助页 login:<key>），不再起同步
    BrowserSession 另开 Chrome 抢 profile。必须 async def：与 hub 同 event
    loop（sync def 会另开 loop，撞 asyncio.Lock 的 loop 绑定）。
    闸门：与问答/归档互斥——同一时间只允许一类任务。冲突时返回 409 + 原因。
    """
    from core.hub import BrowserHub
    from core.task_gate import gate

    try:
        gate.acquire_inspect()
    except TaskGateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    try:
        r = await BrowserHub.instance().check_login(key)
    except TaskGateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        return {"key": key, "logged_in": False, "name": get_provider(key).name, "error": str(e)[:120]}
    finally:
        gate.release_inspect()
    # 持久化登录态
    s = ask._state()
    s["login"][key] = r["logged_in"]
    ask._save(s)
    return r


@router.post("/api/check_all")
async def api_check_all() -> dict:
    """全自动健康检查：遍历所有平台检测登录态（串行，逐个走闸门）。

    改走 hub（同 login/check）。async def 与 hub 同 loop。
    """
    from core.hub import BrowserHub
    from core.task_gate import gate

    hub = BrowserHub.instance()
    results = []
    for key, p in load_providers().items():
        try:
            gate.acquire_inspect()
        except TaskGateError as e:
            results.append({"key": key, "name": p.name, "url": p.url, "logged_in": False, "error": str(e)[:120]})
            continue
        try:
            r = await hub.check_login(key)
            logged = bool(r.get("logged_in"))
            s = ask._state()
            s["login"][key] = logged
            ask._save(s)
            results.append({"key": key, "name": p.name, "url": p.url, "logged_in": logged})
        except Exception as e:
            results.append({"key": key, "name": p.name, "url": p.url, "logged_in": False, "error": str(e)[:120]})
        finally:
            gate.release_inspect()
    return {
        "results": results,
        "ok": [r for r in results if r.get("logged_in")],
        "need": [r for r in results if not r.get("logged_in")],
    }
