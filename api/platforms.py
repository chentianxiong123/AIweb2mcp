"""platforms 路由域（FastAPI APIRouter，路径与函数体由 ui_server 拆分而来，行为不变）。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from core import ask
from core.config import (
    drop_platform_model,
    load_providers,
    platform_models,
    platform_options,
    rename_platform_model,
    save_platform_models,
    save_platform_options,
)

router = APIRouter()


class EnabledReq(BaseModel):
    platform: str
    enabled: bool


@router.post("/api/enabled")
def api_set_enabled(req: EnabledReq) -> dict:
    """供应商启停开关。"""
    return ask.set_enabled(req.platform, req.enabled)


@router.get("/api/platforms")
def api_platforms() -> list[dict]:
    return ask.list_llms()


@router.get("/api/platforms/models")
def api_platform_models() -> dict:
    """所有平台支持的模式（模型）清单：{平台key: [模式名, ...]}。"""
    return {k: platform_models(k)["list"] for k in load_providers()}


@router.get("/api/platforms/{key}/models")
def api_get_models(key: str) -> dict:
    """某平台支持的模式（模型）配置。"""
    try:
        return platform_models(key)
    except KeyError as e:
        raise HTTPException(404, str(e))


@router.get("/api/platforms/{key}/options")
def api_get_options(key: str) -> dict:
    """某平台支持的选型（叠加开关）配置。"""
    try:
        return platform_options(key)
    except KeyError as e:
        raise HTTPException(404, str(e))


class OptionItem(BaseModel):
    # 字段名不能叫 list（会遮蔽内置类型），用 alias 保持前端 wire 格式
    name: str
    opt_type: str = Field(default="toggle", alias="type")
    option_list: list[str] = Field(default_factory=list, alias="list")
    default: str = ""
    maintained: list[str] = Field(default_factory=list)
    # 驱动配置（single 型契约必填）：UI 不带则保留原值；显式带才写（见 save_platform_options）
    selector: str = ""
    item_selector: str = ""

    model_config = {"populate_by_name": True}


class OptionsReq(BaseModel):
    options: list[OptionItem] = Field(default_factory=list)


@router.post("/api/platforms/{key}/options")
def api_save_options(key: str, req: OptionsReq) -> dict:
    """保存某平台支持的选型（叠加开关）配置。"""
    try:
        return save_platform_options(
            key,
            {
                "options": [
                    {
                        "name": it.name,
                        "type": it.opt_type,
                        "list": it.option_list,
                        "default": it.default,
                        "maintained": it.maintained,
                        "selector": it.selector,
                        "item_selector": it.item_selector,
                    }
                    for it in req.options
                ]
            },
        )
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


class ModelsReq(BaseModel):
    # 字段名不能叫 list（会遮蔽内置类型），用 alias 保持前端 wire 格式 {"list": [...]}
    models_list: list[str] = Field(default_factory=list, alias="list")
    default: str = ""
    maintained: list[str] = Field(default_factory=list)
    meta: dict = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


@router.post("/api/platforms/{key}/models")
def api_save_models(key: str, req: ModelsReq) -> dict:
    """保存某平台支持的模式（模型）配置。"""
    try:
        return save_platform_models(
            key, {"list": req.models_list, "default": req.default, "maintained": req.maintained, "meta": req.meta}
        )
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


class RenameModelReq(BaseModel):
    old: str
    new: str


@router.post("/api/platforms/{key}/models/rename")
def api_rename_model(key: str, req: RenameModelReq) -> dict:
    """重命名模式（同步修好引用它的服务绑定）。"""
    try:
        return rename_platform_model(key, req.old, req.new)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/platforms/{key}/models/{name}")
def api_drop_model(key: str, name: str) -> dict:
    """删除模式（正被服务引用时，引用改到该平台 default）。"""
    try:
        return drop_platform_model(key, name)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
