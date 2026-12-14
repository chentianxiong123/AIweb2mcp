"""state 路由域（FastAPI APIRouter，路径与函数体由 ui_server 拆分而来，行为不变）。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from core import cookies

router = APIRouter()


class VaultReq(BaseModel):
    key: str
    name: str
    ok: bool = True


class CookieAddReq(BaseModel):
    key: str
    name: str
    value: str
    domain: str
    path: str = "/"


class CookieDeleteReq(BaseModel):
    key: str
    name: str
    domain: str


@router.post("/api/state/export")
def api_export_state() -> dict:
    p = cookies.export_state()
    return {"ok": True, "path": p}


@router.post("/api/state/import")
def api_import_state() -> dict:
    n = cookies.import_state(str(cookies.DEFAULT_EXPORT))
    return {"ok": True, "count": n}


# ---------- 细颗粒度：per-platform 登录态面板 ----------


@router.get("/api/state/platforms")
def api_state_platforms() -> dict:
    """按平台归类当前 cookie（面板列表数据）。"""
    return {"ok": True, "platforms": list(cookies.platform_cookie_map().values())}


@router.post("/api/state/export-platform")
def api_export_platform(key: str) -> dict:
    return cookies.export_platform(key)


@router.post("/api/state/import-platform")
def api_import_platform(key: str) -> dict:
    try:
        n = cookies.import_platform(key)
        return {"ok": True, "count": n}
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}


@router.post("/api/state/cookie/delete")
def api_cookie_delete(req: CookieDeleteReq) -> dict:
    cookies.delete_cookie(req.key, req.name, req.domain)
    return {"ok": True}


@router.post("/api/state/cookie/add")
def api_cookie_add(req: CookieAddReq) -> dict:
    cookies.add_cookie(req.key, req.name, req.value, req.domain, req.path)
    return {"ok": True}


# ---------- Cookie 保险箱：单平台多账号命名快照 + 替换式切换 ----------


@router.post("/api/state/vault/save")
def api_vault_save(req: VaultReq) -> dict:
    return cookies.vault_save(req.key, req.name)


@router.get("/api/state/vault/list")
def api_vault_list(key: str) -> dict:
    return cookies.vault_list(key)


@router.post("/api/state/vault/switch")
def api_vault_switch(req: VaultReq) -> dict:
    try:
        return cookies.vault_switch(req.key, req.name)
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}


@router.post("/api/state/vault/delete")
def api_vault_delete(req: VaultReq) -> dict:
    try:
        return cookies.vault_delete(req.key, req.name)
    except FileNotFoundError as e:
        return {"ok": False, "error": str(e)}
