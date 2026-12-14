"""sessions 路由域（FastAPI APIRouter，路径与函数体由 ui_server 拆分而来，行为不变）。"""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import sessions, sysapi

router = APIRouter()


class SessionReq(BaseModel):
    consumer: str


# 后台打开任务引用集：create_task 返回的 task 若不被强引用，可能被 GC 提前回收
_OPEN_TASKS: set = set()


@router.get("/api/sessions")
def api_sessions() -> list[dict]:
    """会话池列表（管理面板）。"""
    return sessions.pool.list()


@router.post("/api/sessions/delete")
def api_session_delete(req: SessionReq) -> dict:
    """删除一个会话（按 token）。只删会话池条目，账是历史事实不删。"""
    ok = sessions.pool.delete(req.consumer)
    return {"ok": ok}


@router.post("/api/sessions/open")
async def api_session_open(req: SessionReq) -> dict:
    """在浏览器里真正打开该会话。

    **试探性操作，不阻塞请求**：和探测登录一样，立即返回 202，
    导航在后台 task 里跑（goto 最长 45s 不能挂住 API，也不能破坏主线程）。
    async def：必须与 BrowserHub 同 event loop（sync def 会另开 loop，撞 asyncio.Lock 的 loop 绑定）。
    """
    entry = sessions.pool.get(req.consumer)
    url = (entry or {}).get("url") or ""
    if not url:
        raise HTTPException(status_code=404, detail="该会话没有存过 URL")

    _spawn_open(url, (entry or {}).get("platform") or "")
    return {"accepted": True, "url": url}


def _spawn_open(url: str, platform: str) -> None:
    """后台跑打开任务（不阻塞请求）；保留 task 引用防 GC。"""
    t = asyncio.get_running_loop().create_task(_open_session_bg(url, platform))
    _OPEN_TASKS.add(t)
    t.add_done_callback(lambda _t: _OPEN_TASKS.discard(_t))


async def _open_session_bg(url: str, platform: str) -> None:
    """后台真正执行打开（失败只通知，不影响主流程）。"""
    try:
        from core.hub import BrowserHub

        await BrowserHub.instance().open_session(url)
    except Exception:
        sysapi.notify(platform, False)
