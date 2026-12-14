"""tasks 路由域（FastAPI APIRouter，路径与函数体由 ui_server 拆分而来，行为不变）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import tasks

router = APIRouter()


class TaskClearReq(BaseModel):
    mode: str = "filtered"  # all | filtered | before
    before: float = 0
    confirm: str = ""
    status: str = ""
    platform: str = ""
    q: str = ""
    since: float = 0
    until: float = 0
    client_name: str = ""
    consumer: str = ""
    model: str = ""
    min_duration_ms: int = 0


@router.get("/api/tasks")
def api_tasks(
    page: int = 1,
    page_size: int = 50,
    status: str = "",
    platform: str = "",
    q: str = "",
    since: float = 0,
    until: float = 0,
    client_name: str = "",
    consumer: str = "",
    model: str = "",
    min_duration_ms: int = 0,
    sort: str = "ts",
    order: str = "desc",
) -> dict:
    """任务记录分页查询（管理面板）：筛选/搜索/排序/分页都在服务端。"""
    return tasks.query_tasks(
        page,
        page_size,
        status=status,
        platform=platform,
        q=q,
        since=since,
        until=until,
        client_name=client_name,
        consumer=consumer,
        model=model,
        min_duration_ms=min_duration_ms,
        sort=sort,
        order=order,
    )


@router.get("/api/tasks/export")
def api_tasks_export(
    status: str = "",
    platform: str = "",
    q: str = "",
    since: float = 0,
    until: float = 0,
    client_name: str = "",
    consumer: str = "",
    model: str = "",
    min_duration_ms: int = 0,
) -> list[dict]:
    """按当前筛选导出全部命中记录（JSON）。"""
    return tasks.export_tasks(
        status=status,
        platform=platform,
        q=q,
        since=since,
        until=until,
        client_name=client_name,
        consumer=consumer,
        model=model,
        min_duration_ms=min_duration_ms,
    )


def _task_filters(req: TaskClearReq) -> dict:
    return {
        "status": req.status,
        "platform": req.platform,
        "q": req.q,
        "since": req.since,
        "until": req.until,
        "client_name": req.client_name,
        "consumer": req.consumer,
        "model": req.model,
        "min_duration_ms": req.min_duration_ms,
    }


@router.post("/api/tasks/clear-preview")
def api_tasks_clear_preview(req: TaskClearReq) -> dict:
    """清理预览：返回将删除的条数（前端确认弹窗展示）。"""
    try:
        return tasks.preview_clear(mode=req.mode, before=req.before, **_task_filters(req))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/tasks/clear")
def api_tasks_clear(req: TaskClearReq) -> dict:
    """执行清理（all 模式需 confirm='CLEAR'；filtered 按当前筛选命中删除）。"""
    try:
        return tasks.clear_tasks(mode=req.mode, before=req.before, confirm=req.confirm, **_task_filters(req))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------------------------------------------------------------------------
# AIchat 归档（一个 session 一个 session 抓，导出 JSONL，含搜索记录）
# ---------------------------------------------------------------------------


class ArchiveStartReq(BaseModel):
    platform: str = ""
    limit: int = 0  # 0 = 不限
