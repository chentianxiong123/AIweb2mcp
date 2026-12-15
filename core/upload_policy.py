"""MCP 阶段上传拦截：按平台性质（platforms_data.json）先验，错误上传不进浏览器。

背景：平台性质以前只写在文档里（商汤双入口分开、秘塔只吃图片），代码不认；
错误组合要到浏览器里才爆（或被前端静默吞掉）。现在性质结构化进配置
（upload_doc_accept / upload_image_accept / upload_image_box_index /
upload_mixed_allowed），本模块是唯一拦截口：

平台上传能力现状（2026-12-15 实测，配置为唯一来源）：
- sensetime：文档口+图片口双入口，混发禁止（实测串味）。
- metaso：**文档与图片均禁用**——文档口本就为空；图片会话页无入口、
  首页隐藏 input 靠相机按钮定位不稳定（截图/DOM 实证）。
  解禁条件：会话页出现稳定图片入口后，先配选择器再放开白名单。

- 文档类（`file` 单文件 / `files` 直传改名后）：后缀必须 ∈ upload_doc_accept。
  源码直传改名后恒为 .txt，故只需平台文档口含 .txt 即放行（秘塔无文档口 →
  MCP 阶段明确拦截，不再等平台前端吞文件）。
- 图片类（`images`）：后缀必须 ∈ upload_image_accept；原名直传、不改名。
- 混发：文档与图片同轮 → 按 upload_mixed_allowed 判定（缺省禁止，商汤实测串味）。

拦截返回结构化错误（error_json 同款），由 mcp.webchat 在开浏览器之前返回。
本模块只做纯校验（无 IO、无浏览器），可单测。
"""

from __future__ import annotations

import base64
from pathlib import Path

from core.config import Provider
from core.driver import UploadError

IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
}


def _suffix(name: str) -> str:
    return Path(name).suffix.lower()


def validate_uploads(
    platform: str,
    provider: Provider,
    *,
    file: str = "",
    files: list[dict] | None = None,
    images: list[dict] | None = None,
) -> str:
    """校验本轮上传组合是否符合平台性质。合法返回 ""，非法返回错误说明（中文）。

    - `file`：本地单文件路径，只看后缀（文档口收文档、图片口收图不走这里）。
    - `files`：[{name, b64}]，服务端改名追加 .txt 后直传 → 判据 = 平台文档口含 .txt，
      且每个原名不得是图片后缀（图片藏在 files 里 = 错路，应走 images）。
    - `images`：[{name, b64}]，原名直传，逐个判图片白名单。
    """
    doc_accept = {s.lower() for s in (provider.upload_doc_accept or ())}
    img_accept = {s.lower() for s in (provider.upload_image_accept or ())}
    has_doc = bool(file or files)
    has_img = bool(images)

    # 混发拦截（结构化开关；缺省 False = 禁止，与商汤实测双入口分开一致）
    if has_doc and has_img and not provider.upload_mixed_allowed:
        return (
            f"平台 {platform} 不支持文档与图片同轮混发（upload_mixed_allowed=False）。"
            "请只传文档（files）或只传图片（images），不要同轮混用。"
        )

    if file:
        suf = _suffix(file)
        if suf in img_accept and suf not in doc_accept:
            return (
                f"平台 {platform} 是图片后缀 {suf}，但 file 走文档口。"
                "图片请用 images 参数（原名直传到图片口），不要用 file。"
            )
        if suf not in doc_accept:
            acc = "、".join(sorted(doc_accept)) or "（无文档口）"
            return (
                f"平台 {platform} 文档口不收 {suf or '(无后缀)'} 文件（accept：{acc}）。"
                "源码请改用 files 参数（服务端改名 .txt 直传）；图片请用 images。"
            )

    if files:
        if ".txt" not in doc_accept:
            acc = "、".join(sorted(doc_accept)) or "（无文档口）"
            return (
                f"平台 {platform} 不支持文档直传（accept：{acc}）。"
                "该平台文档文件请把内容塞进 prompt，或换文档口平台（如 sensetime）。"
            )
        bad_img = [it.get("name", "") for it in files if _suffix(it.get("name", "")) in img_accept]
        if bad_img:
            return (
                f"files 里混进了图片 {bad_img}：图片请走 images 参数（原名直传到图片口），不要改名成 .txt 塞进文档口。"
            )

    if images:
        if not img_accept:
            return (
                f"平台 {platform} 图片上传已禁用（upload_image_accept 为空），不支持传图片。"
                "解禁见 platforms_data.json verification_note。"
            )
        bad = [it.get("name", "") for it in images if _suffix(it.get("name", "")) not in img_accept]
        if bad:
            acc = "、".join(sorted(img_accept))
            return f"平台 {platform} 图片口不收 {bad}（accept：{acc}）。文档请用 files 参数。"
    return ""


def reject_message(platform: str, why: str) -> str:
    """拦截说明 → 稳定错误 JSON（与 error_json 同形，下游按 code 决策）。"""
    return f'{{"error": "UPLOAD_REJECTED", "message": "{why}（平台：{platform}）"}}'


def image_payloads(images: list[dict]) -> list[dict]:
    """[{name, b64}] → Playwright FilePayload 列表（原名直传、按后缀给 mime）。

    base64 解码失败 / 文件名为空 → UploadError（明确报错，不静默跳过）。
    图片名带路径时只取 basename（平台只看到文件名；防目录穿越只是显示问题）。
    """
    out: list[dict] = []
    for it in images or []:
        name = Path(str(it.get("name", "")).replace("\\", "/")).name
        if not name:
            raise UploadError("images 里有文件缺少 name（文件名不能为空）")
        try:
            buf = base64.b64decode(it.get("b64", ""), validate=True)
        except Exception as e:
            raise UploadError(f"图片 {name!r} base64 解码失败: {e}") from e
        mime = IMAGE_MIME.get(_suffix(name), "image/png")
        out.append({"name": name, "mimeType": mime, "buffer": buf})
    return out
