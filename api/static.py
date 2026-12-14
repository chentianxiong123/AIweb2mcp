"""static 路由域（FastAPI APIRouter，路径与函数体由 ui_server 拆分而来，行为不变）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from core.config import ROOT

router = APIRouter()

# 前端构建产物路径（本域唯一定义；ui_server 本体的 /assets mount 复用同一常量）
WEB_DIST = ROOT / "web" / "dist"


@router.get("/", response_class=HTMLResponse)
def index() -> str:
    # 托管 React 构建产物（SPA）。产物缺失就**明确报错**，不静默回退内置 HTML
    # （内置旧管理台是陈旧回退方案，早已删掉）。
    idx = WEB_DIST / "index.html"
    if idx.exists():
        return idx.read_text(encoding="utf-8")
    raise HTTPException(500, f"前端未构建：{idx} 缺失（请先在 web/ 跑 npm run build）")


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


@router.get("/favicon.svg", include_in_schema=False)
def favicon_svg() -> FileResponse:
    """页签图标 SVG（现代浏览器）。"""
    f = WEB_DIST / "favicon.svg"
    if not f.exists():
        raise HTTPException(status_code=404)
    return FileResponse(f, media_type="image/svg+xml")


@router.get("/favicon.ico", include_in_schema=False)
def favicon_ico() -> FileResponse:
    """页签图标 ICO（老浏览器兜底）。"""
    f = WEB_DIST / "favicon.ico"
    if not f.exists():
        raise HTTPException(status_code=404)
    return FileResponse(f, media_type="image/x-icon")


@router.get("/{full_path:path}", response_class=HTMLResponse)
def spa_fallback(full_path: str) -> HTMLResponse:
    """前端 URL 路由的深链 fallback。

    已定义的 /api/*、/mcp、/assets 按注册顺序先匹配，这里只接前端路由深链。
    """
    if full_path.startswith(("api", "mcp", "assets")):
        raise HTTPException(status_code=404)
    idx = WEB_DIST / "index.html"
    if not idx.exists():
        raise HTTPException(status_code=404)
    return HTMLResponse(idx.read_text(encoding="utf-8"))
