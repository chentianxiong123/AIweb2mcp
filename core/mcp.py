"""MCP 工具：把网页版大模型包装成 MCP 工具。

**握手选定上游，一次绑定终身复用**（见 docs/architecture-token-binding.md）。

流程：
    list_web_llms()                    列可选上游（平台 + 各平台支持的模式）
    aiweb2mcp_handshake(platform, model) 选定上游 → 拿 token（持久化绑定）
    webchat(prompt, token)             提问；token 决定用哪个上游、复用哪个会话

一个 token = 一个 (平台, 模式) = 一个上游会话，握手后定死。
"""

from __future__ import annotations

import json

from mcp.server.mcpserver import Context, MCPServer

from core.async_ask import ask_llm_async
from core.config import get_timeout, load_providers
from core.errors import error_json, mcp_error_contract

# 元数据：给 MCP 客户端/下游 agent 看的简介 + 使用说明（initialize 时下发）
_SERVER_DESCRIPTION = (
    "网页版大模型 → MCP 工具：握手选上游拿 token，webchat 复用 token 续接（web 问答）；"
    "web 主导写代码模式见 skills/web-led-coding（大模型主导、小模型执行，激活式）。"
)


# 缺 token 时的返回文案：token 改成可选参数（不触发 schema 校验），
# 由这里返回**明确引导**，让模型知道要先握手而不是瞎编一个。
NEED_TOKEN_MSG = (
    "token **只能从 aiweb2mcp_handshake() 获取，不要自己编造**"
    "（编造的 token 每次都是新会话，不会续接）。\n"
    "请先调用 `aiweb2mcp_handshake()` 选定上游并拿到 token，再带上 token 重新调用本工具。"
)
NEED_TOKEN = error_json("NOT_BOUND", NEED_TOKEN_MSG)

mcp = MCPServer(
    "aiweb2mcp",
    description=_SERVER_DESCRIPTION,
    version="0.2.0",
)


@mcp.tool()
@mcp_error_contract
async def aiweb2mcp_handshake(
    ctx: Context,
    platform: str = "",
    client_name: str = "",
) -> str:
    """选定一个上游 AI（**只选平台**），拿到专属 token（整个对话复用它，不要重复握手）。

    下游不需要知道/选择模型、模式、开关、搜索范围——那些由控制台配置，
    握手时自动读取并**冻结进会话**。同一 token 续接时沿用冻结值；
    控制台改配置只影响**新会话**（新握手），不改已绑定 token。

    Args:
        platform: 平台 key（先调 list_web_llms() 看已启用有哪些）。选定后定死。
        client_name: 你自己的客户端名（自报，如 "pi" / "claude-code" / "cursor"），
            只用于在使用记录里辨认是谁在调；不填则显示为 anon。不影响功能。

    Returns:
        你的专属 token + 使用说明。失败时返回 `{"error": ...}`，看返回判断。

    Error codes：
      - BAD_OPTIONS   控制台选型配置非法/未维护，未签发绑定。控制台修正后再握手。
      - INTERNAL_ERROR 未知错误。

    Note：同一个 token 只握手一次。换新对话窗口/换平台/丢 token 时才重新握手。
    """
    import uuid

    from core.sessions import pool

    providers = load_providers()
    if not platform:
        avail = "\n".join(f"- {k}" for k in providers) or "（无）"
        return (
            "错误：必须指定要用的上游平台。\n\n"
            f"可用平台：\n{avail}\n\n"
            '调用 `aiweb2mcp_handshake(platform="<key>")` 重来。'
        )
    if platform not in providers:
        avail = ", ".join(providers) or "（无）"
        return f"错误：未知平台 `{platform}`。可用平台：{avail}"

    # 模型/选项由控制台配置（platforms_data.json），MCP 只选供应商。
    # 握手时把**当前控制台配置值**快照冻结进会话池：
    #   同一 token 续接 → 沿用冻结值（下游无感）
    #   控制台改配置 → 只影响新握手的新会话，不改已绑定 token
    p = providers[platform]
    model = (p.models or {}).get("default", "")
    opts = _default_options(platform)
    if isinstance(opts, str):
        return opts  # 控制台选型配置非法/未维护 → 明确报错，不签发坏绑定

    client = _reported_client(ctx, client_name)
    token = f"{client}-{uuid.uuid4().hex[:8]}"

    # 绑定定死：平台 + 模式 + 选型快照 + 会话（此刻会话还是空的，第一次 webchat 时填 cid/url）
    pool.bind(token, platform, model, count=False, client_name=client, options=opts)
    mdesc = f" / 模式「{model}」" if model else ""
    return (
        f"你的专属 token：`{token}`\n\n"
        f"已选定上游：**{p.name or platform}**{mdesc}（绑定已定死）\n\n"
        f"⚠️ **记住这个 token，之后所有 webchat 都复用它，不要每次提问都重新握手！**\n"
        f"重复握手 = 新 token = 新会话 = 上下文全丢。\n\n"
        f"只在**换新对话窗口 / 明确要换上游 / token 丢了**时才重新握手。"
    )


def _reported_client(ctx: Context | None, reported: str = "") -> str:
    """客户端名：agent 自报 > x-consumer-name 头 > Bearer 前缀 > anon。

    只作展示标签（任务/会话记录里辨认谁在调），不参与鉴权。
    """
    import re

    def clean(raw: str) -> str:
        return re.sub(r"[^a-zA-Z0-9_-]", "-", raw.strip())[:20].strip("-")

    if reported and clean(reported):
        return clean(reported)
    if ctx and ctx.request_context and ctx.request_context.request:
        h = ctx.request_context.request.headers.get("x-consumer-name", "")
        if h and clean(h):
            return clean(h)
    return _client_name(ctx)


def _client_name(ctx: Context | None) -> str:
    """从 Authorization header 取客户端名（便于会话页辨认「谁在调」）。"""
    import re

    if not ctx or not ctx.request_context or not ctx.request_context.request:
        return "anon"
    auth = ctx.request_context.request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        raw = re.sub(r"[^a-zA-Z0-9_-]", "-", auth[7:].strip())[:20]
        if raw:
            return raw
    return "anon"


def _bound_options(pool, token: str, platform: str):
    """该 token 实际走的选型：优先握手快照；老会话无快照时按当前控制台默认补冻结。

    返回 dict 或错误 JSON 字符串（补冻结配置非法时）。
    """
    snap = pool.options_snapshot(token)
    if snap is not None:
        return snap
    opts = _default_options(platform)
    if isinstance(opts, str):
        return opts
    entry = pool.get(token) or {}
    pool.bind(
        token,
        platform,
        entry.get("model", ""),
        entry.get("cid", ""),
        entry.get("url", ""),
        entry.get("title", ""),
        entry.get("client_name", ""),
        options=opts,
        count=False,
    )
    return opts


@mcp.tool()
@mcp_error_contract
async def webchat(
    prompt: str,
    ctx: Context,
    token: str = "",
    file: str = "",
    files: list[dict] | None = None,
    images: list[dict] | None = None,
) -> str:
    """向选定好的上游 AI 提问（传同一个 token 延续上下文）。

    Args:
        prompt: 提问内容。
        token: 握手拿到的专属 token，每轮传同一个（不要重新握手）。
        file: 可选本地文件路径（如 /path/x.txt / x.pdf），提问前上传到平台输入区。
              文件类型受平台白名单限制（不在白名单明确报 UploadError）；
              代码文件（.py/.ts）多数平台不在白名单，建议读内容塞进 prompt。
        files: 可选多文件列表（**逐个文件直传**，不合并），
              每个元素 {"name": "相对路径.py", "b64": "<base64内容>"}。
              **name 是相对路径**（如 `core/login.py`），服务端把 `/` 编码为 `__`、
              原名追加 `.txt` 后上传（`core__login.py.txt`）——平台按后缀放行 .txt，
              原后缀保留在名中，路径不丢；**客户端读文件 + b64encode（纯代码，零 LLM
              token）**，服务端只收内容、内存直传不落盘用完即毁——下游完全不感知
              改名/白名单。语言不限（文本源码）。与 file/images 互斥：传了 files 就忽略 file。含 .txt
              文档口不支持的平台（如 metaso 只吃图片）会在 MCP 阶段直接拦截报错。
        images: 可选图片列表，每个元素 {"name": "x.png", "b64": "<base64图片bytes>"}。
              **原名直传不改名**（平台图片口收 .png/.jpg/.jpeg/.webp 等，后缀须在平台
              图片白名单内）；服务端按后缀给 mimeType，内存直传不落盘。与 documents 同轮
              混发默认禁止（平台 upload_mixed_allowed=False 时，商汤双入口实测串味），
              混发在 MCP 阶段拦截。客户端读文件 + b64encode（纯代码）。

    Returns:
        模型回答文本。失败时返回 `{"error": ...}`，看返回判断。

    Error codes（返回 JSON 的 `error` 字段，下游按码分支，勿解析中文猜）:
      - NOT_BOUND         token 未绑定上游 / 未握手。调 handshake 拿新 token。
      - NOT_LOGGED_IN     上游登录过期。提示用户去控制台重新登录（login/start）。
      - SESSION_LOST      上游会话丢失。重试一次，仍失败则提示重建会话。
      - CAPTCHA           上游要求验证码。提示用户到浏览器里过验证码。
      - SELECTOR_MISS     平台改版，选择器未命中。报修（报平台+页面 URL）。
      - UPLOAD_FAILED     上传未落地/类型不在白名单。换文件或把内容塞 prompt。
      - BUNDLE_FAILED     多文件打包失败。拆开逐个 files 传。
      - GATE_BUSY         任务闸门忙（归档/登录检测占用）。稍后重试。
      - TIMEOUT           等待回答超时。重试一次。
      - PLATFORM_COOLDOWN 上游冷却中。按 message 里的剩余秒等待。
      - BAD_OPTIONS       控制台选型配置非法/未维护。控制台修正配置。
      - INTERNAL_ERROR    未知错误。查服务端日志。

    Example（三步）:
      1. list_web_llms()  → 看有哪些平台
      2. aiweb2mcp_handshake(platform="<key>")  → 拿 token（整个对话复用它）
      3. webchat(prompt="...", token="<token>")  → 提问；续接每轮都传同一 token
    """
    if not token:
        return NEED_TOKEN

    from core.scheduler import scheduler
    from core.sessions import pool
    from core.upload_policy import image_payloads, reject_message, validate_uploads

    platform0, _m = pool.binding(token)
    if platform0 and (file or files or images):
        provider = load_providers().get(platform0)
        if provider is None:
            return reject_message(platform0, f"平台 {platform0} 未在 platforms_data.json 配置上传性质，无法校验上传")
        why = validate_uploads(platform0, provider, file=file, files=files, images=images)
        if why:
            return reject_message(platform0, why)

    # ---- 多文件直传：下游传内容 → 服务端逐个校验改名 → 内存 FilePayload 列表直传 ----
    bundler = None
    file_payloads = None
    if files:
        from core.bundler import stage_from_dicts

        bundler = stage_from_dicts(files)
        file_payloads = bundler.payloads()
    image_list = image_payloads(images) if images else None

    platform, model = pool.binding(token)
    if not platform:
        if bundler:
            bundler.destroy()
        return error_json(
            "NOT_BOUND", '这个 token 没有绑定上游。请调用 `aiweb2mcp_handshake(platform="<key>")` 重新握手拿新 token。'
        )
    # 选项 = 握手时冻结的快照（控制台后来改默认不影响已绑定 token）
    opts = _bound_options(pool, token, platform)
    if isinstance(opts, str):
        if bundler:
            bundler.destroy()
        return opts  # 未维护/非法 → 错误 JSON
    # 绑定的上游冷却中：明确提示，不硬闯（等它恢复）
    if scheduler.cooldown.is_cooling(platform):
        if bundler:
            bundler.destroy()
        # cooldown.status() 返回 {platform: 剩余秒}（float，不是 dict）——直接取。
        remain = scheduler.cooldown.status().get(platform, 0.0)
        return error_json("PLATFORM_COOLDOWN", f"绑定的上游正在冷却（剩约{int(remain)}秒），请稍后再试。")

    try:
        r = await ask_llm_async(
            platform,
            prompt,
            consumer=token,
            model=model,
            options=opts,
            timeout=get_timeout(),
            file=file,
            file_payloads=file_payloads,
            image_payloads=image_list,
        )
    finally:
        # 打包内容用完即毁：内存区清空（不落盘，无临时文件需删）
        if bundler:
            bundler.destroy()
    return r["answer"]


@mcp.tool()
@mcp_error_contract
async def list_web_llms(ctx: Context) -> str:
    """列出已启用的上游（**只供应商**：key/name/desc）。

    不暴露模型/模式/开关/搜索范围——那些是控制台配置项，下游只选平台。
    选定后拿 token，模型与选项由控制台配置决定、握手时冻结进会话，续接不变。
    """
    from core.hub import enabled_platforms

    providers = load_providers()
    out = []
    for k in enabled_platforms():
        p = providers[k]
        out.append({"key": k, "name": p.name or k, "desc": p.desc})
    return json.dumps(out, ensure_ascii=False, indent=2)


def _default_options(platform: str) -> dict | str:
    """取控制台配置的默认选项 → {选项名: 默认值}（MCP 不暴露清单，运行时用配置）。

    校验：default 在 list 里、且维护（maintained）。配置 default 未维护/非法
    → 返回错误 JSON（不静默跑偏：配置错了要让人知道）。无 default = 该维度不动作。
    快照语义（维度模型）：
    - type=toggle：每个开关独立；值为「关」= 页面默认、无需动作，不入快照
      （快照只存需要点开的「开」），多个开关可同时入快照（可叠加）。
    - type=single：维度内互斥单选，选中值必须进快照（如秘塔 搜索范围=全网）。
    """
    providers = load_providers()
    p = providers.get(platform)
    opt_cfg = (p.options if p else {}) or {}
    out = {}
    for name, cfg in opt_cfg.items():
        valid = cfg.get("list") or []
        default = cfg.get("default") or ""
        if not default:
            continue  # 无 default = 该维度不动作
        opt_type = cfg.get("type") or "toggle"
        if opt_type == "toggle" and default == "关":
            continue  # 开关关 = 页面默认、无动作，不入快照（多开关可叠加）
        if default not in valid:
            return error_json("BAD_OPTIONS", f"选项 `{name}` 的默认 `{default}` 非法（可选：{'/'.join(valid)}）")
        maintained = cfg.get("maintained")
        if maintained is None:
            maintained = valid
        if default not in maintained:
            return error_json(
                "NOT_MAINTAINED", f"选项「{name}」的默认「{default}」未维护（平台 {p.name if p else platform}）"
            )
        out[name] = default
    return out


def run_http(host: str, port: int) -> None:
    """以 Streamable HTTP 运行（跨机多下游、单 server 多下游）。"""
    import anyio
    import uvicorn

    app = mcp.streamable_http_app(stateless_http=False)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    anyio.run(lambda: uvicorn.Server(config).serve())
