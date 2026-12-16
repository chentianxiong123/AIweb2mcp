"""async 主流程：BrowserHub + AsyncWebDriver + 平台锁（同域名排队）。

（同步 ask_llm 已删除；本模块是唯一的提问路径。）
- 用常驻浏览器 Hub（单浏览器多 page）
- 平台锁（per-platform，同域名严禁并发，跨域名真并发）
- 全程 async（Playwright async，支持跨平台并发）
"""

from __future__ import annotations

import asyncio
import random
import time

# 限速：**按平台**（不同平台 = 不同账号，风控独立）。
# 全局限速会让不同平台互相拖累：A 睡限速时 B 拿不到锁，
# 而且 B 的等待量按 A 的上次调用算 → 两平台启动被拉开 2 倍间隔。
# ── 自愈（整轮只 1 次）：页面僵死类失败才刷新重导航重试；
# 本地确定性错误（UploadError/BundlerError）、登录/会话失效、验证码不刷直接抛。
# 刷新方式：不 page.reload（商汤单页刷新丢选中会话），重走完整导航。
# Playwright TimeoutError（Locator.click 被遮罩拦截等）与内置 TimeoutError
# 不是同一个类（playwright._impl._errors.TimeoutError），两者都要收。
from playwright.async_api import TimeoutError as _PlaywrightTimeout

from core import sessions, sysapi, tasks
from core.config import get_headless, get_interval, get_provider
from core.driver import LoginExpiredError, SessionLostError
from core.drivers import get_driver
from core.hub import BrowserHub
from core.scheduler import scheduler
from core.task_gate import gate

_HEALABLE = (TimeoutError, _PlaywrightTimeout)
_HEAL_MAX_RETRIES = 1
_rate_locks: dict[str, asyncio.Lock] = {}
_rate_last: dict[str, float] = {}


async def _rate_limit_async(platform: str) -> None:
    """提问前的随机间隔（async 版，按平台独立）。"""
    lo, hi = get_interval()
    lock = _rate_locks.get(platform)
    if lock is None:
        lock = _rate_locks[platform] = asyncio.Lock()
    async with lock:
        now = time.monotonic()
        wait = random.uniform(lo, hi) - (now - _rate_last.get(platform, 0.0))
        if wait > 0:
            await asyncio.sleep(wait)
        _rate_last[platform] = time.monotonic()


async def _open_ready_async(page, provider) -> None:
    """跳转平台页并等就绪元素（async）。"""
    await page.goto(provider.url, wait_until="domcontentloaded", timeout=45000)
    if provider.ready_selector:
        try:
            await page.locator(provider.ready_selector).first.wait_for(state="visible", timeout=30000)
        except Exception:
            pass


async def ask_llm_async(
    platform: str,
    prompt: str,
    consumer: str = "",
    model: str = "",
    options: dict | None = None,
    timeout: float = 90.0,
    file: str = "",
    file_payload: dict | None = None,
    file_payloads: list[dict] | None = None,
    image_payloads: list[dict] | None = None,
) -> dict:
    """向网页版大模型提问（async，平台锁串行，跨平台可并发）。

    consumer 为下游身份（token），绑定持久会话：一个 token = 一个上游会话。
    model 为平台模型/模式（如秘塔 简洁/深入），握手时定死。
    file 为可选本地文件路径（如 .txt/.pdf/.md），提问前上传到平台输入区；
    文件类型受平台白名单限制（不在白名单会明确报 UploadError）。
    file_payload 为可选**内存上传** {"name", "buffer", "mime"}（不落盘，Playwright
    FilePayload），与 file 互斥：传了 file_payload 就用内存上传（源码打包场景）。
    file_payloads 为可选**多文件直传** [{"name","mimeType","buffer"}, ...]（每个文件
    独立上传，平台原生多文件接收）；优先级高于 file_payload/file，三者互斥以
    file_payloads > file_payload > file 顺序取第一个非空。
    image_payloads 为可选**图片直传**（原名、不改名，走图片口）；与文档同轮时平台性质
    已在 MCP 阶段拦截（upload_mixed_allowed），到这里的组合是合法的。
    返回 {"answer", "conversation_id", "platform"}。

    **没有本地缓存**：每次都真实访问上游，账 = 上游真实消耗。
    """
    if not prompt.strip():
        raise ValueError("prompt 不能为空")
    if not consumer:
        raise ValueError("consumer（token）不能为空")

    t0 = time.time()
    hub = BrowserHub.instance()
    await hub.start()

    # 全局任务闸门：问答与归档/登录检测互斥（禁止两个一起用）
    gate.acquire_chat()
    try:
        page = None
        async with hub.lock(platform):
            try:
                await _rate_limit_async(platform)
                provider = get_provider(platform)

                # 持久化池：token → (平台, 模式, 会话)
                entry = sessions.pool.get(consumer) or {}
                client_name = entry.get("client_name", "")  # 握手自报名（任务记录展示用）
                cid = entry.get("cid") or ""
                # 续接第一（硬规矩）：token 已问过（calls>=1，touch 前快照）
                # 但 cid/url 为空 = 上轮首问没绑上（配置错/形态变了）。此时**拒绝**，
                # 绝不静默新开会话——重复开会话会把账号刷爆（千问事故）。
                # 注意：刚握手 calls=0 不拒（首问合法新开）；本轮 touch 在判定之后做，
                # 避免首问被自身 touch 误判（mock/首轮回归）。
                if entry and (not cid and not entry.get("url")) and int(entry.get("calls") or 0) >= 1:
                    raise RuntimeError(
                        f"token {consumer!r} 已有提问记录但未绑定会话（cid/url 为空），"
                        "拒绝新开会话以免刷爆账号。请删掉该 token 重新握手（走管理台删除）。"
                    )
                if entry:
                    sessions.pool.touch(consumer)  # 每次使用刷新 last_used（管理台 /api/sessions 排序依赖）

                async def _one_round() -> str:
                    nonlocal page
                    page = await hub.ensure_page(platform)
                    drv = get_driver(platform)(page, provider, headless=get_headless())
                    if entry.get("url"):
                        await drv.goto_session(entry["url"])
                    elif cid:
                        await drv.resume(cid)
                    else:
                        await _open_ready_async(page, provider)
                        await drv.new_chat()
                    if (entry.get("url") or cid) and not await drv.session_alive():
                        sessions.pool.delete(consumer)
                        raise SessionLostError(
                            "token 绑定的上游会话已失效（被删/过期），已自动解绑。请重新握手拿新 token。"
                        )
                    if not await drv.check_logged_in():
                        raise LoginExpiredError(
                            f"平台 {platform} 登录态失效（页面没有登录标志/出现登录入口），请在管理台重新登录后再试"
                        )
                    is_new = not entry.get("url") and not cid
                    await drv.set_model(model if is_new else None)
                    await drv.set_options(options)
                    if image_payloads:
                        await drv.upload_images(image_payloads)
                    elif file_payloads:
                        await drv.upload_payloads(file_payloads)
                    elif file_payload:
                        await drv.upload_payload(
                            file_payload["name"], file_payload["buffer"], file_payload.get("mime", "text/plain")
                        )
                    elif file:
                        await drv.upload_file(file)
                    await drv.send(prompt)
                    return await drv.wait_answer(prompt, timeout=timeout)

                healed = False
                try:
                    answer = await _one_round()
                except _HEALABLE:
                    if healed:
                        raise
                    healed = True
                    # 自愈：刷新重导航整轮重试 1 次（不 page.reload，见 _HEALABLE 注释）；
                    # 重试用新 page（僵死页标记不健康后 ensure_page 重建）。
                    hub.mark_unhealthy(platform)
                    page = None
                    answer = await _one_round()  # 新 page 整轮重走 = 真刷新（故障为一次性页面状态）
                assert page is not None  # _one_round 成功必已建页
                drv = get_driver(platform)(page, provider, headless=get_headless())
                # 主功能只抓正文。思考区/搜索结果嗅探已移出主功能（归档功能另做，
                # 一个 session 一个 session 从头抓到尾，连带搜索记录）。
                result_cid = cid or await drv.current_cid()
                # session_by_url=False 的平台（商汤）URL 无会话 id，不存 url，
                # 让主流程走 resume(cid) 按会话标识续接
                result_url = page.url if drv.session_by_url else ""

                # URL 型平台首问后必须拿到会话 id——拿不到就是配置/形态不符
                # （如千问 conversation_url_fmt 猜错），明确报错不静默绑空，
                # 否则下一轮续接必然新会话、下游被骗（续接第一）。
                if drv.session_by_url and not result_cid:
                    raise RuntimeError(
                        f"平台 {platform} 首问后 URL 未出现会话 id"
                        f"（pattern={provider.conversation_id_pattern!r}，当前 URL={page.url!r}），"
                        "配置与平台实际形态不符，请核对 conversation_id_pattern/conversation_url_fmt"
                    )

                scheduler.commit(platform)
                if result_cid:
                    # 平台/模式保持握手时的绑定（传空 = 不改）
                    sessions.pool.bind(consumer, platform, model, result_cid, result_url, count=False)
                sysapi.notify(platform, True)
                # 任务日志（轻量运维事实，不记 token；用量统计在归档时做）
                tasks.log_task(
                    platform,
                    "done",
                    duration_ms=int((time.time() - t0) * 1000),
                    consumer=consumer,
                    client_name=client_name,
                    model=model,
                )
                return {"answer": answer, "conversation_id": result_cid, "platform": platform, "model": model}
            except Exception as exc:
                from core.driver import BundlerError, UploadError

                # 文件校验/打包失败是本地错误，不该触发平台冷却（商汤没收到请求）
                if not isinstance(exc, (UploadError, BundlerError)):
                    scheduler.on_error(platform)
                    sysapi.notify(platform, False)
                # 环境修复（非兜底）：本次照常报错，但把 page 标记不健康，
                # 下次请求前重建——不让下一次复用可能僵死的 page。
                hub.mark_unhealthy(platform)
                # 失败也记一条任务日志（不记 token）
                tasks.log_task(
                    platform,
                    "error",
                    duration_ms=int((time.time() - t0) * 1000),
                    consumer=consumer,
                    client_name=client_name,
                    model=model,
                    error=f"{type(exc).__name__}: {exc}",
                    url=getattr(page, "url", "") if page is not None else "",
                )
                raise
    finally:
        gate.release_chat()
