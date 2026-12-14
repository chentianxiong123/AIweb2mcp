"""archive 路由域（FastAPI APIRouter，路径与函数体由 ui_server 拆分而来，行为不变）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import archive
from core.config import (
    load_providers,
)
from core.task_gate import TaskGateError

router = APIRouter()


class ArchiveStartReq(BaseModel):
    platform: str = ""
    limit: int = 0  # 0 = 不限


@router.get("/api/archive/platforms")
def api_archive_platforms() -> dict:
    """已适配归档的平台。

    mock 平台（key 以 mock 开头）懒注册——遍历配置里的平台，mock 开头的
    触发 get_adapter 注册，这样归档面板能选到它们（不碰真上游）。
    """
    plats = list(archive.supported_platforms())
    for key in load_providers():
        if key.startswith("mock"):
            try:
                archive.get_adapter(key)  # 触发懒注册
                if key not in plats:
                    plats.append(key)
            except Exception:
                pass
    return {"platforms": plats}


@router.post("/api/archive/start")
async def api_archive_start(req: ArchiveStartReq) -> dict:
    """启动归档（后台任务，立即返回 job_id）。

    闸门：归档与问答/登录检测互斥——有别的任务在跑就直接报错，不排队。
    """

    try:
        return archive.archive_start(req.platform, req.limit)
    except TaskGateError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except (KeyError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/api/archive/status")
def api_archive_status(job_id: str = "") -> dict:
    """归档进度。"""
    return archive.archive_status(job_id)


@router.get("/api/archive/records")
def api_archive_records(platform: str = "", limit: int = 200, q: str = "") -> list[dict]:
    """归档记录列表（最新在前）。"""
    return archive.read_records(platform=platform or None, limit=limit, query=q)


@router.get("/api/archive/export")
def api_archive_export(platform: str = "", format: str = "jsonl") -> str:
    """导出归档（jsonl / json）。"""
    return archive.archive_export(platform=platform, fmt=format)
