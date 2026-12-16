"""AIchat 归档层：一个 session 一个 session 从头抓到尾，导出 JSONL（含搜索记录）。

设计见 docs/archive-design.md。

要点：
- **走站点自己的 API**，不抓 DOM（DOM 天天改，API 很少改）
- **页面内 fetch**：在已登录的浏览器上下文里发请求 —— 同一网络栈、同一 cookie，
  零指纹差异（Python 直连会被 Cloudflare 403）
- **节奏慢速是风控要求**，不是性能旋钮（抄 pplx-tools / scrapemychats / gpt-exporter）
- **可断点续跑**：已归档的 session id 记在 state.json，重跑只补新的
- 归档失败**显式记录**，不静默跳过

对外：
    archive_start(platform, limit) -> job_id   启动后台归档
    archive_status() -> dict                         进度
    archive_records(platform, q, limit) -> list      列出记录
    archive_export(platform, fmt) -> str             导出
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.browser_spec import persistent_context_kwargs
from core.config import DATA_DIR, Provider, get_api_request_delay, get_archive_delay, get_provider
from core.selectors_sensetime import (
    MARKDOWN_TEXT,
    MSG_CONTAINER,
    REFERENCE_TITLE_MARK,
    STOP_INDICATOR,
    THINKING_BODY,
    THINKING_CONTAINER,
    USER_QUESTION,
    WEBSEARCH_BAR,
    WEBSEARCH_REF,
)
from core.sensetime_sidebar import HIST_CONTENT as _SIDEBAR_CONTENT
from core.sensetime_sidebar import HIST_ITEM as _SIDEBAR_ITEM
from core.sensetime_sidebar import ensure_side_open as _sidebar_ensure_open
from core.store import append_jsonl, read_json, write_json
from core.task_gate import TaskGateError, gate
from core.waiting import POLL_DELAY
from core.waiting import settle as _settle_page

ARCHIVE_DIR = DATA_DIR / "archive"
ERRORS_FILE = ARCHIVE_DIR / "errors.jsonl"
SCHEMA_VERSION = 1

# 三个档位：(最小间隔秒, 最大间隔秒, 是否导航到会话页)
#
# 数字基准（参考项目实测值）：
#   pplx-tools     10–20s 随机/会话，分页 ≥3s，二次取块 ≥4s，永不并发
#   scrapemychats ~10–20s/会话，逐级退避，被限流后永久变慢
#   gpt-exporter   ≥6.1s 地板，429 后 60/120/240/480/900s
#   chatgpt2notion 1.0–1.5s（<50 会话），100+ 会话 → 2.0–3.5s
#
# 用户要求：**宁愿慢也不要快**，尽量不要被限流 → 默认档比参考项目更保守。


# ---------------------------------------------------------------------------
# 平台适配器
# ---------------------------------------------------------------------------


class BaseAdapter:
    """平台归档适配器基类。

    **统一契约（规范化）**：对外只暴露 `iter_sessions(page)` —— 流式产出
    已完成的会话记录（每条一个 record dict）。归档主循环只认这一个生成器，
    一边抓一边落盘（中断可续，checkpoint 友好）。

    内部实现方式由平台自选（这是**平台细节**，不是对外的第二条路线）：
      - DOM 路线：侧边栏收集会话 → 逐个点开 → 读页面已渲染的内容
        （适合 API 加密的平台，如商汤）
      - API 路线：列表 API + 详情 API（适合 API 明文的平台）

    旧的 list_sessions / fetch_session 是内部两段式实现，可被子类复用或覆盖；
    平台若更适合"点开才知道 id"（如商汤），直接实现 iter_sessions 即可。
    """

    platform = ""
    #: 该平台的会话详情页 URL 模板（导航模式用）
    chat_url = ""
    #: 该平台是否有可用的归档端点；False 时归档明确报错，不静默跳过
    supported = False

    def __init__(self, platform: str | None = None, chat_url: str | None = None) -> None:
        #: 平台标识（记录进 JSONL 的 platform 字段）。默认用类属性；
        #: 同一适配器逻辑可服务多个同构平台（如 mock-a/mock-b 复用同一适配器）时
        #: 在注册时传 platform 覆盖。
        if platform is not None:
            self.platform = platform
        #: 会话详情页 URL 模板（mock 域名不同，可覆盖）
        if chat_url is not None:
            self.chat_url = chat_url

    async def list_sessions(self, page) -> list[dict]:
        raise NotImplementedError

    async def fetch_session(self, page, sid: str) -> dict:
        raise NotImplementedError

    async def _api_delay(self) -> None:
        """API 版每请求限速（防风控）。DOM 版（点击/滚动/渲染）本来就慢，
        不用调；仅 API 版 _fetch/_api_fetch 开头调用。0=关闭。"""
        delay = get_api_request_delay() / 1000.0
        if delay > 0:
            await asyncio.sleep(delay)

    async def iter_sessions(self, page):
        """默认实现：两段式（列表 → 逐个详情）组合成流。

        平台若只能"点开才知道 id"（DOM 路线），直接覆盖本方法。
        """
        sessions = await self.list_sessions(page)
        for s in sessions:
            yield await self.fetch_session(page, s["id"])


class MetasoAdapter(BaseAdapter):
    """秘塔（metaso.cn）。端点实测见 docs/metaso-archive-api.md。

    ⚠️ `/search/{id}` 会重跑搜索（消耗上游 token）——绝不能导航到那里。
    """

    platform = "metaso"
    supported = True
    chat_url = "https://metaso.cn/chat/{id}"

    HISTORY = (
        "/api/search-history?pageIndex={page}&pageSize={size}"
        "&extraTypes=1&extraTypes=4&extraTypes=5&extraTypes=6&extraTypes=7"
    )

    async def _fetch(self, page, path: str) -> Any:
        """页面内 fetch（同源、带 cookie、同一网络栈）。

        每个请求前先限速（宁可慢也不要快）。
        """
        await self._api_delay()
        res = await page.evaluate(
            """async (path) => {
                const r = await fetch(path, {credentials: 'include'});
                const t = await r.text();
                return {status: r.status, body: t};
            }""",
            path,
        )
        if res["status"] >= 400:
            raise RuntimeError(f"HTTP {res['status']}: {path}")
        try:
            data = json.loads(res["body"])
        except json.JSONDecodeError as e:
            raise RuntimeError(f"响应不是 JSON: {path} ({e})") from e
        if isinstance(data, dict) and data.get("errCode") not in (0, None):
            raise RuntimeError(f"站点返回错误 {data.get('errCode')}: {data.get('errMsg')} ({path})")
        return data.get("data", data)

    async def list_sessions(self, page) -> list[dict]:
        out: list[dict] = []
        page_index = 0
        page_size = 20
        while True:
            data = await self._fetch(page, self.HISTORY.format(page=page_index, size=page_size))
            items = (data or {}).get("content") or []
            for it in items:
                out.append(
                    {
                        "id": str(it.get("id")),
                        "title": it.get("question") or it.get("description") or "",
                        "created_at": it.get("createTime"),
                        "mode": it.get("mode") or "",
                        "preview": it.get("description") or "",
                    }
                )
            pageable = (data or {}).get("pageable") or {}
            total_pages = int(pageable.get("totalPages") or 1)
            page_index += 1
            if page_index >= total_pages or not items:
                break
            # 分页之间也限速（pplx-tools: 分页 ≥3s）
        return out

    async def fetch_session(self, page, sid: str) -> dict:
        sess = await self._fetch(page, f"/api/session/{sid}?pageIndex=0&pageSize=100")
        results = (sess or {}).get("results") or []
        result = results[0] if results else {}
        branch = await self._fetch(page, f"/api/conversation/{sid}/branched-messages")

        answer = result.get("answer") or ""
        references = result.get("references") or []
        src_by_ref = {}
        for r in references:
            ref_id = (r.get("display") or {}).get("refer_id")
            src_by_ref[ref_id] = r

        messages = self._build_messages(branch, answer, references, src_by_ref)

        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": (sess or {}).get("question") or "",
            "url": self.chat_url.format(id=sid),
            "created_at": (sess or {}).get("createTime"),
            "updated_at": result.get("createTime"),
            "mode": (sess or {}).get("mode") or "",
            "model": (sess or {}).get("model") or "",
            "messages": messages,
            "extraction": {
                "source": "api",
                "strategy": "session+branched",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": len(references),
            },
            "capture_errors": [],
        }

    # -- 内部：消息树 → 统一消息列表 ------------------------------------

    def _build_messages(self, branch: dict, answer: str, references: list, src_by_ref: dict) -> list[dict]:
        msgs: list[dict] = []
        path_msgs = (branch or {}).get("activePathMessages") or []
        for m in path_msgs:
            role = (m.get("role") or "").upper()
            content = m.get("content") or {}
            if role == "USER":
                msgs.append(
                    {"role": "user", "content": content.get("text") or "", "sources": [], "ts": m.get("createTime")}
                )
                continue
            # ASSISTANT：thinking 流 + 最终答案
            thinking: list[dict] = []
            final_text = ""  # 本条回答的正文 = 自己 stages 里最后一个 type:text
            for stage in content.get("stages") or []:
                for t in stage.get("texts") or []:
                    txt = t.get("text") or ""
                    if not txt.strip():
                        continue
                    thinking.append(
                        {
                            "type": t.get("type"),
                            "text": txt,
                            "duration_ms": t.get("durationMillis"),
                            "origin_refs": t.get("originReferNums") or [],
                        }
                    )
                    if t.get("type") == "text":
                        final_text = txt  # 保留最后一个 text 段作为正文
            # content 优先用本条 stages 的回答正文；顶层 answer 仅作 fallback
            # （顶层 answer 是 session API 的 result.answer，只有带来源的搜索
            #   回答才有值；普通对话为空。逐条取自己的 text 才对得上多轮。）
            msgs.append(
                {
                    "role": "assistant",
                    "content": final_text or answer,
                    "thinking": thinking,
                    "sources": [self._source(r) for r in references],
                    "ts": m.get("createTime"),
                }
            )
        return msgs

    @staticmethod
    def _source(r: dict) -> dict:
        return {
            "ref_id": (r.get("display") or {}).get("refer_id"),
            "title": r.get("title") or "",
            "url": r.get("link") or "",
            "snippet": r.get("matched_snippet") or "",
            "date": r.get("date") or "",
            "publish_date": r.get("publish_date") or "",
            "author": r.get("author") or "",
            "article_type": r.get("article_type") or "",
        }


class SenseTimeAdapter(BaseAdapter):
    """商汤（sensetime / SenseNova Chat）DOM 版归档适配器。

    商汤 API 双向加密（__data__ AES），无法走 API 路线 → 改 DOM。
    对外仍模拟标准契约（list_sessions + fetch_session，默认 iter_sessions 组合），
    主循环不感知"它是 DOM 路线"。

    内部机制（实测见 /tmp/probe_st_*.py）：
      - 会话列表：侧边栏 .chat-history-item 虚拟滚动，无稳定 id
      - 会话 id：点击某条触发的 GET session/info?session_id={uuid}（明文）
      - 会话内容：content_msg-container（有 MarkdownText = assistant，无 = user）
    """

    platform = "sensetime"
    supported = True
    chat_url = "https://chat.sensetime.com/"
    # 选择器唯一定义在 core.sensetime_sidebar；此处只作类级别名供本类引用
    _HIST_ITEM = _SIDEBAR_ITEM
    _HIST_CONTENT = _SIDEBAR_CONTENT
    _MD = MARKDOWN_TEXT  # 唯一定义在 core.selectors_sensetime
    _THINK = THINKING_BODY  # 深度思考正文容器（实测 2026-12-10）
    _SID_RE = re.compile(r"session_id=([0-9a-f-]{20,})")

    def __init__(self, platform: str | None = None, chat_url: str | None = None):
        super().__init__(platform, chat_url)
        self._seen: set[str] = set()
        from core.config import get_provider

        self._prov = get_provider(self.platform or "sensetime")

    @property
    def p(self) -> Provider:
        """平台配置（Provider）：websearch/thinking 选择器都从这里读。

        懒加载（__init__ 时 get_provider），避免 adapter 单例构造早于 config 就绪。
        """
        return self._prov

    async def _ensure_side_open(self, page) -> None:
        """委托 core.sensetime_sidebar.ensure_side_open（全仓唯一实现）。"""
        await _sidebar_ensure_open(page)

    async def _open_session_by_index(self, page, idx: int) -> str:
        """点第 idx 条 → 拦截 session/info URL 返回 session id（未命中给 ''）。"""
        sid_box: list[str] = []

        async def on_resp(resp):
            try:
                m = self._SID_RE.search(resp.url)
                if m:
                    sid_box.append(m.group(1))
            except Exception:
                pass

        page.on("response", on_resp)
        try:
            items = page.locator(self._HIST_ITEM)
            await items.nth(idx).click()
            # 事件驱动：等 Stop 消失（生成中 → 生成完），替代固定 sleep
            stop_sel = STOP_INDICATOR
            try:
                await page.wait_for_selector(stop_sel, state="hidden", timeout=30000)
            except Exception:
                pass  # Stop 没出现过（会话不在生成）→ 直接读
            # 关键：Stop 隐藏**不代表消息区已渲染**（会话切换是异步的）。
            # 若不等渲染直接 _read_messages，会读到空 → 误报「无消息」。
            await self._wait_messages_rendered(page)
        finally:
            page.remove_listener("response", on_resp)
        return sid_box[0] if sid_box else ""

    async def _wait_messages_rendered(self, page, timeout: float = 30.0) -> None:
        """点会话后等消息区渲染出内容（事件驱动，不靠 Stop/固定 sleep）。

        商汤点侧边栏会话是异步切换：Stop 隐藏（或从未出现）后消息区还要时间
        渲染历史消息。不等就 _read_messages 会拿空 → 误报「无消息（DOM）」。
        """
        sel = f"{MSG_CONTAINER}, {USER_QUESTION}"  # 唯一定义在 core.selectors_sensetime
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            n = await page.evaluate(f"""() => {{
                let c = 0;
                document.querySelectorAll({json.dumps(sel)}).forEach(e => {{
                    if ((e.innerText || '').trim()) c++;
                }});
                return c;
            }}""")
            if n > 0:
                return
            await asyncio.sleep(POLL_DELAY)

    async def _read_websearch(self, page) -> list[str]:
        """读当前页已展开的联网搜索来源（websearch 条点开后的 chatContentWebSearch）。

        格式：「找到了 N 篇资料作为参考」+ 若干「标题\n来源\n角标」块。
        返回原始文本列表（每块 = 一个展开容器），配对由 _read_messages 做。
        没展开/没搜索 → 空列表（不静默造数据）。
        """
        sel = self.p.websearch_content_selector or ""
        if not sel:
            return []
        raw = await page.evaluate(
            "(sel) => { const out = [];"
            " document.querySelectorAll(sel).forEach(function(e) {"
            "  if (e.offsetParent) { const t = (e.innerText||'').trim(); if (t) out.push(t.slice(0, 4000)); }"
            " }); return out; }",
            sel,
        )
        return raw

    async def _read_messages(self, page) -> list[dict]:
        """读消息区：user（PopUser_question-text）/ assistant（content_msg-container，
        有 MarkdownText）+ 深度思考正文（Thinking_body，与同容器内 MarkdownText 配对）
        + 联网搜索来源（websearch 条，可展开读取；展开态才读得到）。

        thinking 形状与秘塔 API 归档一致（list of {type, text}），
        record_usage 对两种平台统一处理。

        来源 URL 嗅探（多轮安全）：商汤把来源 URL 藏在 React fiber props（DOM 只渲染
        标题/域名，点击才 window.open(url)）。user 消息收集时向上 6 层配对自己的
        chatContentWebSearch（每轮 user 各配各的，多轮互不串），读其文本 bar 的同时，
        逐条 reference-popover 向上 fiber 找 url prop，按 DOM 顺序得 wurls，交给
        _parse_sources 按索引回填。wurls 长度与来源条目一一对应；嗅探失败的条目留空。
        """
        ref_sel = self.p.websearch_ref_selector or WEBSEARCH_REF
        raw = await page.evaluate(
            """(refSel, userSel, barSel, msgSel, mdSel, thinkSel, thinkBoxSel, titleMark) => {
          const out = [];
          // user 消息：PopUser_question-text（同轮次挂上它自己的搜索面板 bar + URL 列表 wurls）
          document.querySelectorAll(userSel).forEach((c) => {
            const text = ((c.innerText || '') + '').trim();
            if (!text) return;
            let bar = ''; let wurls = []; let sib = c.parentElement;
            for (let d = 0; d < 6 && sib; d++) {
              const w = sib.querySelector(barSel);
              if (w && w.offsetParent) {
                bar = (w.innerText || '').trim().slice(0, 4000);
                w.querySelectorAll(refSel).forEach((it) => {
                  // 条目根 = 自身含 title 子元素的 reference-popover（排除 -title/-footer 子元素
                  // ——它们 class 含 'reference-popover' 子串会被 refSel 误匹配）
                  if (!it.querySelector('[class*="' + titleMark + '"]')) return;
                  let url = '';
                  const fk = Object.keys(it).find(function(k){ return k.indexOf('__reactFiber$') === 0; });
                  let fiber = fk ? it[fk] : null;
                  for (let x = 0; x < 5 && fiber; x++) {
                    const mp = fiber.memoizedProps || {};
                    if (typeof mp.url === 'string' && mp.url.indexOf('http') === 0) { url = mp.url; break; }
                    fiber = fiber.return;
                  }
                  wurls.push(url);
                });
                break;
              }
              sib = sib.parentElement;
            }
            out.push({role: 'user', text: text.slice(0, 8000), bar: bar, wurls: wurls});
          });
          // assistant 消息：content_msg-container（有 MarkdownText）
          document.querySelectorAll(msgSel).forEach((c) => {
            const isMd = !!c.querySelector(mdSel);
            if (!isMd) return;
            const text = ((c.innerText || '') + '').trim();
            const thinkIn = c.querySelector(thinkSel);
            let thinkText = thinkIn ? ((thinkIn.innerText || '').trim().slice(0, 8000)) : '';
            if (!thinkText) {
              let sib = c.parentElement;
              for (let d = 0; d < 3 && sib; d++) {
                const tc = sib.querySelector(thinkBoxSel);
                if (tc) { thinkText = (tc.innerText || '').trim().slice(0, 8000); break; }
                sib = sib.parentElement;
              }
            }
            if (text || thinkText) {
              out.push({role: 'assistant', text: text, think: thinkText});
            }
          });
          return out;
        }""",
            [
                ref_sel,
                USER_QUESTION,
                WEBSEARCH_BAR,
                MSG_CONTAINER,
                MARKDOWN_TEXT,
                THINKING_BODY,
                f"{THINKING_CONTAINER} {THINKING_BODY}",
                REFERENCE_TITLE_MARK,
            ],
        )
        msgs: list[dict] = []
        # 来源配对：user 消息收集时已同轮次抓到它自己的搜索面板文本（bar）+ 嗅探到的
        # URL 列表（wurls，按 DOM 顺序）。没展开/没搜索 → 空。再兜底读页面上已展开的容器。
        expanded_blocks = await self._read_websearch(page)
        for m in raw:
            role, text = m.get("role"), m.get("text") or ""
            if role == "assistant":
                thinking = [{"type": "deep", "text": m.get("think")}] if m.get("think") else []
                msgs.append({"role": "assistant", "content": text, "thinking": thinking, "sources": [], "ts": None})
            elif text:
                msgs.append(
                    {
                        "role": "user",
                        "content": text,
                        "sources": self._parse_sources(m.get("bar") or "", expanded_blocks, m.get("wurls") or []),
                        "ts": None,
                    }
                )
        return msgs

    def _parse_sources(self, bar_text: str, expanded_blocks: list[str], urls: list[str] | None = None) -> list[dict]:
        """把「找到了 N 篇资料…\n标题\n来源\n角标」拆成来源列表。

        bar_text = 该 user 消息同轮次抓到的已展开搜索面板全文（chatContentWebSearch）；
        expanded_blocks = 页面上已展开的搜索容器（兜底）。都没内容 → []。
        urls = 同轮次 reference-popover 逐条嗅探到的 URL（按 DOM 顺序，与来源条目一一对应）；
        按索引回填，嗅探失败/长度不齐的条目 url 留空（不静默造数据）。
        """
        text = bar_text or (expanded_blocks[-1] if expanded_blocks else "")
        if not text:
            return []
        lines = [ln for ln in text.split("\n") if ln.strip()]
        urls = urls or []
        sources: list[dict] = []
        i = 0
        if lines and lines[0].startswith("找到了"):
            i = 1
        while i < len(lines):
            title = lines[i].strip()
            if not title or title.isdigit():
                i += 1
                continue
            src = ""
            if i + 1 < len(lines) and lines[i + 1].strip() and not lines[i + 1].strip().isdigit():
                src = lines[i + 1].strip()
                i += 2
            else:
                i += 1
            url = urls[len(sources)] if len(sources) < len(urls) else ""
            sources.append({"title": title[:300], "source": src[:200], "url": url, "snippet": "", "date": ""})
        return sources

    async def list_sessions(self, page) -> list[dict]:
        """扫侧边栏虚拟滚动，收集去重后的会话（{id, title, created_at}）。"""
        await self._ensure_side_open(page)
        sessions: list[dict] = []
        seen: set[str] = set()
        stable_rounds = 0
        max_rounds = 25
        while stable_rounds < 5 and max_rounds > 0:
            titles = await page.evaluate(
                r"""(itemSel, contentSel) => {
              const out = [];
              document.querySelectorAll(itemSel).forEach(el => {
                const t = el.querySelector(contentSel);
                out.push(t ? t.innerText.trim() : '');
              });
              return out;
            }""",
                [self._HIST_ITEM, self._HIST_CONTENT],
            )
            new_found = 0
            for t in titles:
                if not t or t in seen:
                    continue
                seen.add(t)
                new_found += 1
                sessions.append({"id": self._hash_sid(t), "title": t, "created_at": None, "mode": ""})
            scrolled = await page.evaluate(r"""() => {
              let deepest = null, maxTop = -1;
              for (const el of document.querySelectorAll('*')) {
                const r = el.getBoundingClientRect();
                if (r.top > maxTop && r.top < 120) { maxTop = r.top; deepest = el; }
              }
              if (deepest && deepest.scrollHeight > deepest.clientHeight) {
                const before = deepest.scrollTop;
                deepest.scrollTop = deepest.scrollHeight;
                return deepest.scrollTop - before;
              }
              window.scrollBy(0, 2000);
              return -1;
            }""")
            if new_found == 0:
                stable_rounds += 1
            else:
                stable_rounds = 0
            if scrolled in (0, -1):
                stable_rounds += 1
            max_rounds -= 1
            await _settle_page(page, 800)  # 虚拟列表滚动后等渲染过渡
        self._seen = seen | self._seen
        return sessions

    async def _expand_all_websearch(self, page) -> None:
        """点开当前页所有未展开的搜索提示条（toggle）：展开后来源面板才在 DOM 里。

        已展开的不重复点（再点 = 收起）。点完等渲染。
        """
        sel = self.p.websearch_bar_selector or ""
        if not sel:
            return
        n = await page.evaluate(
            """([sel, barSel]) => {
              const els = [...document.querySelectorAll(sel)].filter(e => e.offsetParent);
              const bars = els.filter(e => !e.parentElement.querySelector(barSel));
              bars.slice(0, 20).forEach(e => { e.click(); });
              return bars.length;
            }""",
            [sel, WEBSEARCH_BAR],
        )
        if n:
            await _settle_page(page, 2500)  # 来源面板渲染过渡（业务完成仍以读到内容为准）

    async def fetch_session(self, page, sid: str) -> dict:
        """按 sid（title 哈希）定位会话并读 DOM。"""
        await self._ensure_side_open(page)
        titles = await page.evaluate(
            r"""(itemSel, contentSel) => {
          const out = [];
          document.querySelectorAll(itemSel).forEach(el => {
            const t = el.querySelector(contentSel);
            out.push(t ? t.innerText.trim() : '');
          });
          return out;
        }""",
            [self._HIST_ITEM, self._HIST_CONTENT],
        )
        idx = next((i for i, t in enumerate(titles) if self._hash_sid(t) == sid), None)
        if idx is None:
            raise RuntimeError(f"商汤会话 {sid[:12]} 未在侧边栏找到")
        await self._open_session_by_index(page, idx)
        # 点开未展开的搜索提示条（来源面板才进 DOM；展开后不收起——
        # 收起会让来源从 DOM 消失，读不到）
        await self._expand_all_websearch(page)
        msgs = await self._read_messages(page)
        if not msgs:
            raise RuntimeError(f"商汤会话 {sid[:12]} 无消息（DOM）")
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": titles[idx],
            "url": self.chat_url,
            "created_at": None,
            "updated_at": None,
            "mode": "",
            "model": "",
            "messages": msgs,
            "extraction": {
                "source": "dom",
                "strategy": "sidebar_click_intercept",
                "complete": len(msgs) > 0,
                "message_count": len(msgs),
                "source_count": sum(len(m.get("sources") or []) for m in msgs if m.get("role") == "user"),
            },
            "capture_errors": [],
        }

    @staticmethod
    def _hash_sid(title: str) -> str:
        import hashlib

        return hashlib.sha1(title.encode("utf-8")).hexdigest()[:16]


# 适配器实例缓存（类由 core.platforms 统一注册表给出，见 register_platform）
_ADAPTERS: dict[str, BaseAdapter] = {}


class QwenAdapter(BaseAdapter):
    """千问国际版（chat.qwen.ai）归档适配器。API 版。

    端点实测（2026-12-16）：
    - 列表：GET /api/v2/chats/?page=N&exclude_project=true → data 数组
      （id/title/created_at）
    - 详情：GET /api/v2/chats/{id}?direction=up&limit=50 → data.chat.messages
      （user: content 字符串；assistant: content_list[]，phase=answer 正文 /
      thinking_summary 思考 / web_search 来源）+ data.chat.history.pagination
      （has_more_older=true 时用 before=oldest_id 分页拉更早）
    - 认证：页面内 fetch + Authorization Bearer <token> + source: web +
      version: <qwen-chat-fe/N.N.N/>（从 performance 资源 URL 抓）——裸 fetch
      缺 version/source 会 401（实测：只带 Bearer → 401；带 source+version → 200）

    **绝不并发**：列表/详情都是主动 fetch（页面内），调用方（_run_job_locked）
    串行 + archive_page_delay_ms 慢速间隔。
    """

    platform = "qwen_intl"
    supported = True
    chat_url = "https://chat.qwen.ai/c/{id}"

    _VER_RE = re.compile(r"qwen-chat-fe/([0-9.]+)/")

    async def _version(self, page) -> str:
        """从已加载资源 URL 抓前端版本（qwen-chat-fe/<ver>/），失败给占位。"""
        try:
            ver = await page.evaluate(
                """() => {
                    const res = performance.getEntriesByType('resource').map(e=>e.name);
                    for (const u of res) {
                        const m = u.match(/qwen-chat-fe\\/([0-9.]+)\\//);
                        if (m) return m[1];
                    }
                    for (const s of document.querySelectorAll('script[src]')) {
                        const m = s.src.match(/qwen-chat-fe\\/([0-9.]+)\\//);
                        if (m) return m[1];
                    }
                    return '';
                }"""
            )
            return str(ver or "")
        except Exception:
            return ""

    async def _api_fetch(self, page, path: str) -> Any:
        """页面内 fetch（同源、带 cookie + Bearer + source + version）。"""
        await self._api_delay()
        ver = await self._version(page)
        res = await page.evaluate(
            """async (args) => {
                const [path, ver] = args;
                const tok = localStorage.getItem('token') || '';
                const h = {'Accept': 'application/json', 'Authorization': 'Bearer ' + tok,
                           'source': 'web'};
                if (ver) h['version'] = ver;
                const r = await fetch(path, {credentials: 'include', headers: h});
                const t = await r.text();
                return {status: r.status, body: t};
            }""",
            [path, ver],
        )
        if res["status"] >= 400:
            raise RuntimeError(f"HTTP {res['status']}: {path}")
        try:
            return json.loads(res["body"])
        except json.JSONDecodeError as e:
            raise RuntimeError(f"响应不是 JSON: {path} ({e})") from e

    async def list_sessions(self, page) -> list[dict]:
        """分页拉全部会话（/api/v2/chats/?page=N）。"""
        out: list[dict] = []
        page_idx = 1
        while True:
            data = await self._api_fetch(
                page, f"/api/v2/chats/?page={page_idx}&exclude_project=true"
            )
            items = (data or {}).get("data") or []
            if not isinstance(items, list) or not items:
                break
            for it in items:
                out.append(
                    {
                        "id": str(it.get("id") or ""),
                        "title": it.get("title") or it.get("name") or "",
                        "created_at": it.get("created_at") or it.get("createdAt") or "",
                    }
                )
            page_idx += 1
            if len(items) < 20:
                break
        return out

    async def fetch_session(self, page, sid: str) -> dict:
        """详情 API + 分页拉全消息 + 归一化。"""
        all_msgs: list[dict] = []
        before = ""
        for _round in range(200):  # 防死循环上限
            q = f"/api/v2/chats/{sid}?direction=up&limit=50"
            if before:
                q += f"&before={before}"
            data = await self._api_fetch(page, q)
            d = (data or {}).get("data") or {}
            chat = d.get("chat") or {}
            msgs = chat.get("messages") or []
            if isinstance(msgs, list):
                all_msgs = msgs + all_msgs  # 旧的在前面
            pag = (chat.get("history") or {}).get("pagination") or {}
            if not pag.get("has_more_older"):
                break
            before = str(pag.get("oldest_id") or "")
            if not before:
                break

        messages = self._build_messages(all_msgs)
        title = (d or {}).get("title") or ""
        created = (d or {}).get("created_at") or ""
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": title,
            "url": self.chat_url.format(id=sid),
            "created_at": created,
            "updated_at": (d or {}).get("updated_at") or "",
            "model": "",
            "messages": messages,
            "extraction": {
                "source": "api",
                "strategy": "chats+chat",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": 0,
            },
            "capture_errors": [],
        }

    @staticmethod
    def _build_messages(msgs: list[dict]) -> list[dict]:
        """归一化：user=content；assistant=content_list（answer 正文 / thinking 思考）。"""
        out: list[dict] = []
        for m in msgs or []:
            role = (m.get("role") or "").lower()
            if role == "user":
                out.append(
                    {"role": "user", "content": m.get("content") or "", "sources": [], "ts": m.get("timestamp")}
                )
            elif role == "assistant":
                body = ""
                thinking: list[dict] = []
                for c in m.get("content_list") or []:
                    if not isinstance(c, dict):
                        continue
                    phase = c.get("phase") or ""
                    txt = c.get("content") or ""
                    if phase == "answer" and txt:
                        body = (body + "\n" + txt).strip() if body else txt
                    elif phase in ("thinking_summary", "thinking") and txt:
                        thinking.append({"type": phase, "text": txt})
                out.append(
                    {
                        "role": "assistant",
                        "content": body or (m.get("content") or ""),
                        "thinking": thinking,
                        "sources": [],
                        "ts": m.get("timestamp"),
                    }
                )
        return out


class QwenCNAdapter(BaseAdapter):
    """千问国内版（qianwen.com）归档适配器。API 版。

    端点实测（2026-12-16）：
    - 列表：POST chat2-api.qianwen.com/api/v2/session/page/list
      body {limit, next_token, sort_field:modifiedTime, need_filter_tag:true}
      → data.list（id/title）+ data.next_token / data.have_next_page（token 分页）
    - 详情：GET chat2-api.qianwen.com/api/v1/session/msg/list
      ?return_response_messages=true&session_id=<sid>
      → data.list[]（每记录 request_messages + response_messages）
    - 消息：user=request_messages[].content；assistant=response_messages 最后一个
      非空 content（正文，multi_load/iframe 型；signal/post、bar/progress 是流式
      标记，正文取最后非空）
    - 跨域（chat2-api.qianwen.com）：页面内 fetch + credentials:include（cookie
      认证，无 Bearer；CORS 前端同架构已允许，实测 POST/GET 都成功）
    - query 参数（biz_id/chat_client/ut）：从已加载前端请求 URL 抓 ut（否则
      用兜底 b9e36791）；实测硬编码也可用。

    **绝不并发**：调用方串行 + archive_page_delay_ms 慢速。
    """

    platform = "qwen"
    supported = True
    chat_url = "https://www.qianwen.com/chat/{id}"

    _API = "https://chat2-api.qianwen.com"
    _BASE_Q = "biz_id=ai_qwen&chat_client=h5&device=pc&fr=pc&pr=qwen"

    async def _query(self, page) -> str:
        """抓 ut（已加载前端请求 URL），失败用兜底。"""
        try:
            ut = await page.evaluate(
                """() => {
                    const res = performance.getEntriesByType('resource').map(e=>e.name);
                    for (const u of res) {
                        const m = u.match(/[?&]ut=([a-z0-9]+)/);
                        if (m && /qianwen\\.com/.test(u)) return m[1];
                    }
                    return '';
                }"""
            )
            return str(ut or "b9e36791")
        except Exception:
            return "b9e36791"

    async def _fetch(self, page, path: str, method: str = "GET", body: Any = None) -> Any:
        """跨域页面内 fetch（cookie 认证）。"""
        await self._api_delay()
        ut = await self._query(page)
        url = f"{self._API}{path}"
        sep = "&" if "?" in path else "?"
        url += f"{sep}{self._BASE_Q}&ut={ut}"
        res = await page.evaluate(
            """async (args) => {
                const [url, method, body] = args;
                const opts = {method, credentials: 'include'};
                if (method === 'POST') {
                    opts.headers = {'Content-Type': 'application/json'};
                    opts.body = JSON.stringify(body || {});
                }
                const r = await fetch(url, opts);
                const t = await r.text();
                return {status: r.status, body: t};
            }""",
            [url, method, body],
        )
        if res["status"] >= 400:
            raise RuntimeError(f"HTTP {res['status']}: {path}")
        try:
            return json.loads(res["body"])
        except json.JSONDecodeError as e:
            raise RuntimeError(f"响应不是 JSON: {path} ({e})") from e

    async def list_sessions(self, page) -> list[dict]:
        """next_token 分页拉全部会话。"""
        out: list[dict] = []
        next_token = ""
        for _round in range(500):
            data = await self._fetch(
                page,
                "/api/v2/session/page/list",
                method="POST",
                body={
                    "limit": 50,
                    "next_token": next_token,
                    "sort_field": "modifiedTime",
                    "need_filter_tag": True,
                },
            )
            d = (data or {}).get("data") or {}
            items = d.get("list") or []
            if not isinstance(items, list) or not items:
                break
            for it in items:
                out.append(
                    {
                        "id": str(it.get("id") or it.get("session_id") or ""),
                        "title": it.get("title") or it.get("name") or "",
                        "created_at": it.get("create_time") or it.get("created_at") or "",
                    }
                )
            if not d.get("have_next_page"):
                break
            next_token = str(d.get("next_token") or "")
            if not next_token:
                break
        return out

    async def fetch_session(self, page, sid: str) -> dict:
        """详情 API + 消息归一化。"""
        data = await self._fetch(
            page,
            f"/api/v1/session/msg/list?return_response_messages=true&session_id={sid}",
        )
        d = (data or {}).get("data") or {}
        records = d.get("list") or []
        messages = self._build_messages(records)
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": "",
            "url": self.chat_url.format(id=sid),
            "created_at": "",
            "updated_at": "",
            "model": "",
            "messages": messages,
            "extraction": {
                "source": "api",
                "strategy": "session/msg/list",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": 0,
            },
            "capture_errors": [],
        }

    @staticmethod
    def _build_messages(records: list[dict]) -> list[dict]:
        """归一化：request_messages（user）+ response_messages 最后非空 content（assistant）。"""
        out: list[dict] = []
        for rec in records or []:
            if not isinstance(rec, dict):
                continue
            # user：request_messages 首个非空文本
            req_txt = ""
            for rm in rec.get("request_messages") or []:
                if isinstance(rm, dict) and (rm.get("content") or ""):
                    req_txt = str(rm.get("content") or "")
                    break
            if req_txt:
                out.append({"role": "user", "content": req_txt, "sources": [], "ts": rec.get("create_time")})
            # assistant：response_messages 最后一个非空 content
            resp_txt = ""
            for rm in rec.get("response_messages") or []:
                if isinstance(rm, dict) and (rm.get("content") or ""):
                    resp_txt = str(rm.get("content") or "")
            if resp_txt:
                out.append({"role": "assistant", "content": resp_txt, "sources": [], "ts": rec.get("create_time")})
        return out


class KimiAdapter(BaseAdapter):
    """Kimi（kimi.com）归档适配器。API 详情 + DOM 列表。

    端点实测（2026-12-16）：
    - 详情：POST /apiv2/kimi.gateway.chat.v1.ChatService/ListMessages
      body {chat_id, page_size:100} → messages[]（role/status/blocks）
      认证：Bearer <access_token>（localStorage）+ credentials:include
    - 消息：user=block.text.content；assistant=block.text.content（正文）+
      block.think.content（思考）；block.stage/multiStage 是流式标记
    - 列表：**不主动拉 API**（kimi 会话可能上千条，用户红线：测试只 1-2
      会话、绝不碰全部）——用 DOM 兜底（侧边栏 a[href*=/chat/] 滚动收集，
      前端渲染多少算多少，参考项目 _fetch_from_dom 模式）

    **绝不并发**：调用方串行 + archive_page_delay_ms 慢速。
    """

    platform = "kimi"
    supported = True
    chat_url = "https://www.kimi.com/chat/{id}"

    _LIST_MSGS = "/apiv2/kimi.gateway.chat.v1.ChatService/ListMessages"

    async def _api_post(self, page, path: str, body: Any) -> Any:
        """页面内 fetch + Bearer（localStorage access_token）。"""
        await self._api_delay()
        res = await page.evaluate(
            """async (args) => {
                const [path, body] = args;
                const tok = localStorage.getItem('access_token') || '';
                const r = await fetch(path, {
                    method: 'POST', credentials: 'include',
                    headers: {'Content-Type': 'application/json',
                              'Authorization': 'Bearer ' + tok},
                    body: JSON.stringify(body || {}),
                });
                const t = await r.text();
                return {status: r.status, body: t};
            }""",
            [path, body],
        )
        if res["status"] >= 400:
            raise RuntimeError(f"HTTP {res['status']}: {path}")
        try:
            return json.loads(res["body"])
        except json.JSONDecodeError as e:
            raise RuntimeError(f"响应不是 JSON: {path} ({e})") from e

    async def list_sessions(self, page) -> list[dict]:
        """DOM 兜底：侧边栏 a[href*=/chat/] 滚动收集（不主动 API 拉全）。"""
        out: dict[str, dict] = {}
        prev = -1
        stable = 0
        while stable < 3:
            current = await page.evaluate(
                """() => {
                    const seen = {};
                    for (const a of document.querySelectorAll('a[href]')) {
                        const m = a.href.match(/\\/chat\\/([0-9a-f-]{8,})/);
                        if (m) seen[m[1]] = {id: m[1], title: a.innerText?.trim() || a.textContent?.trim() || ''};
                    }
                    return seen;
                }"""
            )
            if len(current) > prev:
                out.update(current)
                prev = len(current)
                stable = 0
            else:
                stable += 1
            await page.mouse.wheel(0, 6000)
            await page.wait_for_timeout(1200)
        return list(out.values())

    async def fetch_session(self, page, sid: str) -> dict:
        """详情 API（ListMessages）+ 消息归一化。"""
        data = await self._api_post(page, self._LIST_MSGS, {"chat_id": sid, "page_size": 100})
        msgs = (data or {}).get("messages") or []
        messages = self._build_messages(msgs)
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": "",
            "url": self.chat_url.format(id=sid),
            "created_at": "",
            "updated_at": "",
            "model": "",
            "messages": messages,
            "extraction": {
                "source": "api",
                "strategy": "ListMessages",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": 0,
            },
            "capture_errors": [],
        }

    @staticmethod
    def _build_messages(msgs: list[dict]) -> list[dict]:
        """归一化：user/assistant 的 block.text.content（正文）+ think.content（思考）。"""
        out: list[dict] = []
        for m in msgs or []:
            if not isinstance(m, dict):
                continue
            role = (m.get("role") or "").lower()
            body = ""
            thinking: list[dict] = []
            for b in m.get("blocks") or []:
                if not isinstance(b, dict):
                    continue
                txt = b.get("text") or {}
                txt_s = txt.get("content") if isinstance(txt, dict) else txt
                if txt_s and role in ("user", "assistant"):
                    body = (body + "\n" + str(txt_s)).strip() if body else str(txt_s)
                th = b.get("think") or {}
                th_s = th.get("content") if isinstance(th, dict) else th
                if th_s:
                    thinking.append({"type": "thinking", "text": str(th_s)})
            if body or thinking:
                out.append(
                    {
                        "role": role if role in ("user", "assistant") else "assistant",
                        "content": body,
                        "thinking": thinking or None,
                        "sources": [],
                        "ts": m.get("createTime"),
                    }
                )
        return out


class ZhipuAdapter(BaseAdapter):
    """智谱（original.chatglm.cn 老版）归档适配器。API 被动拦截。

    端点实测（2026-12-16）：
    - 消息：GET /chatglm/mainchat-api/conversation/main_messages
      ?assistant_id=<aid>&conversation_id=<sid>&page=N&page_size=30
      → result.messages[]（每轮：input + output）
    - 消息归一化：user=input.content[].text；assistant=output.parts[].content[]
      的 type=text（正文）+ type=think（思考）；tool_calls 跳过
    - 认证：Bearer JWT（前端自动带；主动 fetch 缺 header → 400）——因此
      **被动拦截**（page.on('response') 等前端自己请求），不主动 fetch
    - 会话页导航 main_messages 是只读消息列表（**不重跑**，安全）
    - 列表：/chatglm/agent-api/v2/conversation/list（不主动拉，用户红线）

    **绝不并发**：调用方串行 + archive_page_delay_ms 慢速。
    """

    platform = "zhipu"
    supported = True
    chat_url = "https://original.chatglm.cn/main/alltoolsdetail?lang=zh&cid={id}"

    _MSG = "/chatglm/mainchat-api/conversation/main_messages"

    async def _wait_messages(self, page, sid: str, timeout: float = 30.0) -> list[dict]:
        """被动拦截：打开会话页，等前端自己请求 main_messages，抓响应。"""
        captured: list[Any] = []

        def on_resp(r):
            try:
                if self._MSG in r.url and sid in r.url:
                    captured.append(r)
            except Exception:
                pass

        page.on("response", on_resp)
        try:
            await page.goto(self.chat_url.format(id=sid), wait_until="domcontentloaded", timeout=45000)
            deadline = time.monotonic() + timeout
            while not captured and time.monotonic() < deadline:
                await asyncio.sleep(0.5)
        finally:
            page.remove_listener("response", on_resp)
        if not captured:
            raise RuntimeError(f"平台 zhipu main_messages 未响应（会话 {sid}）")
        try:
            data = await captured[0].json()
        except Exception as e:
            raise RuntimeError(f"平台 zhipu main_messages 响应解析失败（会话 {sid}）") from e
        return (data.get("result") or {}).get("messages") or []

    async def list_sessions(self, page) -> list[dict]:
        """被动拦截：打开首页，等前端自己请求会话列表（v2/conversation/list）。
        不主动拉全（用户红线：数据巨多绝不碰全部）。"""
        captured: list[Any] = []

        def on_resp(r):
            try:
                if "/chatglm/agent-api/v2/conversation/list" in r.url:
                    captured.append(r)
            except Exception:
                pass

        page.on("response", on_resp)
        try:
            await page.goto("https://original.chatglm.cn/", wait_until="domcontentloaded", timeout=45000)
            deadline = time.monotonic() + 20
            while not captured and time.monotonic() < deadline:
                await asyncio.sleep(0.5)
        finally:
            page.remove_listener("response", on_resp)
        if not captured:
            return []
        try:
            data = await captured[0].json()
        except Exception:
            return []
        items = ((data.get("result") or {}).get("list") or [])
        return [
            {
                "id": str(it.get("conversation_id") or it.get("id") or ""),
                "title": it.get("title") or it.get("name") or "",
                "created_at": it.get("create_time") or "",
            }
            for it in items
            if isinstance(it, dict)
        ]

    async def fetch_session(self, page, sid: str) -> dict:
        """被动拦截 main_messages + 归一化。"""
        msgs = await self._wait_messages(page, sid)
        messages = self._build_messages(msgs)
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": "",
            "url": self.chat_url.format(id=sid),
            "created_at": "",
            "updated_at": "",
            "model": "",
            "messages": messages,
            "extraction": {
                "source": "api",
                "strategy": "main_messages 被动拦截",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": 0,
            },
            "capture_errors": [],
        }

    @staticmethod
    def _build_messages(msgs: list[dict]) -> list[dict]:
        """归一化：user=input.content[].text；assistant=output.parts[].content[text].text + [think].text。"""
        out: list[dict] = []
        for m in msgs or []:
            if not isinstance(m, dict):
                continue
            # user：input.content[].text
            usr = ""
            for c in ((m.get("input") or {}).get("content") or []):
                if isinstance(c, dict) and c.get("text"):
                    usr = str(c.get("text"))
                    break
            if usr:
                out.append({"role": "user", "content": usr, "sources": [], "ts": m.get("create_time")})
            # assistant：output.parts[].content[text].text + [think].text
            body = ""
            thinking: list[dict] = []
            for p in ((m.get("output") or {}).get("parts") or []):
                if not isinstance(p, dict):
                    continue
                for c in (p.get("content") or []):
                    if not isinstance(c, dict):
                        continue
                    typ = c.get("type")
                    txt = str(c.get("text") or "")
                    if typ == "text" and txt:
                        body = (body + "\n" + txt).strip() if body else txt
                    elif typ == "think":
                        th = str(c.get("think") or txt or "")
                        if th:
                            thinking.append({"type": "thinking", "text": th})
            if body or thinking:
                out.append(
                    {
                        "role": "assistant",
                        "content": body,
                        "thinking": thinking or None,
                        "sources": [],
                        "ts": m.get("update_time") or m.get("create_time"),
                    }
                )
        return out


class WenxinAdapter(BaseAdapter):
    """文心（wenxin.baidu.com）归档适配器。列表 API 含消息（historyData）。

    端点实测（2026-12-16）：
    - 会话列表+消息：GET /csaitab/history/list?rn=20&req_type=4&from=chat_search
      &token=<token> → data.historyData（每个键一个会话对象：sessionId + msgList）
      ——列表就含完整消息（无需单独详情 API）
    - 认证：token 参数（URL 查询，前端生成；fetch 不带 → status:-3 token is invalid）
      token 从前端 history/list 请求 URL 被动抓
    - 消息归一化：user=msgList[].query[].data.text.query；assistant=
      msgList[].chatResponse[].data.message.content.generator[] 的
      component=markdown-yiyan → data.value（正文拼接）+ thinkingSteps（思考）
    - 搜索详情页 /search/<id>：实测**无重跑**（无 searchV2/重跑 API，messages/list
      只读）——安全

    **绝不并发**：调用方串行 + archive_page_delay_ms 慢速。
    """

    platform = "wenxin"
    supported = True
    chat_url = "https://wenxin.baidu.com/search/{id}"

    _HISTORY = "/csaitab/history/list?rn={rn}&req_type=4&from=chat_search&token={token}"

    async def _get_token(self, page) -> str:
        """被动抓前端 history/list 请求的 token。"""
        token_holder: list[str] = []

        def on_req(r):
            try:
                if "/csaitab/history/list" in r.url:
                    m = re.search(r"[?&]token=([^&]+)", r.url)
                    if m and not token_holder:
                        token_holder.append(m.group(1))
            except Exception:
                pass

        page.on("request", on_req)
        try:
            await page.goto(self.chat_url.format(id=""), wait_until="domcontentloaded", timeout=45000)
            deadline = time.monotonic() + 15
            while not token_holder and time.monotonic() < deadline:
                await asyncio.sleep(0.4)
        finally:
            page.remove_listener("request", on_req)
        if not token_holder:
            raise RuntimeError("平台 wenxin token 未捕获（history/list 未请求）")
        return token_holder[0]

    async def _fetch_history(self, page, token: str, rn: int = 20) -> dict:
        """GET history/list → historyData（每个键一个会话对象）。"""
        await self._api_delay()
        res = await page.evaluate(
            """async (url) => {
                const r = await fetch(url, {credentials: 'include'});
                const t = await r.text();
                return {status: r.status, body: t};
            }""",
            self._HISTORY.format(rn=rn, token=token),
        )
        if res["status"] >= 400:
            raise RuntimeError(f"HTTP {res['status']}: history/list")
        try:
            data = json.loads(res["body"])
        except json.JSONDecodeError as e:
            raise RuntimeError(f"history/list 响应不是 JSON ({e})") from e
        if (data.get("status") or 0) not in (0, None):
            raise RuntimeError(f"history/list status={data.get('status')}: {data.get('message')}")
        return (data.get("data") or {}).get("historyData") or {}

    @staticmethod
    def _iter_sessions(hd) -> list[dict]:
        """historyData 可能是 list 或 dict（每键/每元素一个会话对象）。"""
        if isinstance(hd, list):
            return [s for s in hd if isinstance(s, dict)]
        if isinstance(hd, dict):
            return [s for s in hd.values() if isinstance(s, dict)]
        return []

    async def list_sessions(self, page) -> list[dict]:
        """historyData 每元素一个会话。"""
        token = await self._get_token(page)
        hd = await self._fetch_history(page, token)
        out: list[dict] = []
        for sess in self._iter_sessions(hd):
            out.append(
                {
                    "id": str(sess.get("sessionId") or ""),
                    "title": self._last_query(sess),
                    "created_at": sess.get("updateTime") or "",
                }
            )
        return out

    @staticmethod
    def _last_query(sess: dict) -> str:
        """最后一条用户查询作为标题。"""
        for m in reversed(sess.get("msgList") or []):
            q = WenxinAdapter._query_text(m)
            if q:
                return q
        return ""

    @staticmethod
    def _query_text(m: dict) -> str:
        """msgList[].query[].data.text.query。"""
        for q in (m.get("query") or []):
            t = (q.get("data") or {}).get("text") or {}
            if t.get("query"):
                return str(t.get("query"))
        return ""

    async def fetch_session(self, page, sid: str) -> dict:
        """historyData 里找 sid → msgList 归一化。"""
        token = await self._get_token(page)
        hd = await self._fetch_history(page, token, rn=100)
        sess = next((s for s in self._iter_sessions(hd) if str(s.get("sessionId") or "") == sid), None)
        if sess is None:
            raise RuntimeError(f"平台 wenxin 会话 {sid} 不在 history/list 前 100 条（数据巨多需翻页，待支持）")
        messages = self._build_messages(sess.get("msgList") or [])
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": self._last_query(sess),
            "url": self.chat_url.format(id=sid),
            "created_at": sess.get("updateTime") or "",
            "updated_at": sess.get("updateTime") or "",
            "model": "",
            "messages": messages,
            "extraction": {
                "source": "api",
                "strategy": "history/list 含消息",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": 0,
            },
            "capture_errors": [],
        }

    @staticmethod
    def _build_messages(msg_list: list[dict]) -> list[dict]:
        """归一化：query（user）+ markdown-yiyan value（assistant 正文）+ thinkingSteps（思考）。"""
        out: list[dict] = []
        for m in msg_list or []:
            if not isinstance(m, dict):
                continue
            usr = WenxinAdapter._query_text(m)
            if usr:
                out.append({"role": "user", "content": usr, "sources": [], "ts": ""})
            body = ""
            thinking: list[dict] = []
            for cr in (m.get("chatResponse") or []):
                content = ((cr.get("data") or {}).get("message") or {}).get("content") or {}
                for g in (content.get("generator") or []):
                    comp = (g or {}).get("component")
                    d = (g or {}).get("data") or {}
                    if comp == "markdown-yiyan":
                        val = str(d.get("value") or "")
                        if val:
                            body = (body + "\n" + val).strip() if body else val
                    elif comp == "thinkingSteps" and d:
                        # 思考（data.referenceList 等）
                        thinking.append({"type": "thinking", "text": str(d)[:2000]})
            if body or thinking:
                out.append(
                    {
                        "role": "assistant",
                        "content": body,
                        "thinking": thinking or None,
                        "sources": [],
                        "ts": "",
                    }
                )
        return out


class DeepSeekAdapter(BaseAdapter):
    """DeepSeek（chat.deepseek.com）归档适配器。DOM 版（消息无 HTTP 详情 API，
    页面 DOM 渲染）。

    DOM 实测（2026-12-16）：
    - 消息：div.ds-message（每轮一条）；user=ds-collapsible-text；assistant=
      ds-assistant-message-main-content（正文 markdown）
    - 列表：不主动拉 API（用户红线：上千条会话绝不碰全部）——DOM 侧边栏
      a[href*=/a/chat/s/] 收集
    - 滚动加载：向上滚动加载历史（会话消息多），事件驱动稳定判完成

    **绝不并发**：调用方串行 + archive_page_delay_ms 慢速。
    """

    platform = "deepseek"
    supported = True
    chat_url = "https://chat.deepseek.com/a/chat/s/{id}"

    _MSG = 'div.ds-message'
    _USER = '[class*="ds-collapsible-text"]'
    _AI = '[class*="ds-assistant-message-main-content"]'

    async def _scroll_load(self, page, timeout: float = 25.0) -> None:
        """向上滚动加载历史，直到消息数稳定。"""
        prev = -1
        stable = 0
        deadline = time.monotonic() + timeout
        while stable < 3 and time.monotonic() < deadline:
            n = await page.evaluate(f"document.querySelectorAll('{self._MSG}').length")
            if n != prev:
                prev = n
                stable = 0
            else:
                stable += 1
            await page.mouse.wheel(0, -2500)
            await page.wait_for_timeout(1000)

    async def list_sessions(self, page) -> list[dict]:
        """DOM 侧边栏 a[href*=/a/chat/s/] 收集（不主动 API 拉全）。"""
        out: dict[str, dict] = {}
        prev = -1
        stable = 0
        while stable < 3:
            current = await page.evaluate(
                """() => {
                    const seen = {};
                    for (const a of document.querySelectorAll('a[href]')) {
                        const m = a.href.match(/\\/a\\/chat\\/s\\/([0-9a-f-]{8,})/);
                        if (m) seen[m[1]] = {id: m[1], title: a.innerText?.trim() || a.textContent?.trim() || ''};
                    }
                    return seen;
                }"""
            )
            if len(current) > prev:
                out.update(current)
                prev = len(current)
                stable = 0
            else:
                stable += 1
            await page.mouse.wheel(0, 6000)
            await page.wait_for_timeout(1200)
        return list(out.values())

    async def fetch_session(self, page, sid: str) -> dict:
        """DOM 提取 ds-message（user/assistant）+ 滚动加载。"""
        await page.goto(self.chat_url.format(id=sid), wait_until="domcontentloaded", timeout=45000)
        # 等消息渲染
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            n = await page.evaluate(f"document.querySelectorAll('{self._MSG}').length")
            if n > 0:
                break
            await asyncio.sleep(0.8)
        await page.wait_for_timeout(3000)
        await self._scroll_load(page)
        messages = await page.evaluate(
            """() => {
                const out = [];
                for (const m of document.querySelectorAll('div.ds-message')) {
                    const u = m.querySelector('[class*="ds-collapsible-text"]');
                    const a = m.querySelector('[class*="ds-assistant-message-main-content"]');
                    if (u && u.innerText?.trim()) out.push({role:'user', content:u.innerText.trim()});
                    else if (a && a.innerText?.trim()) out.push({role:'assistant', content:a.innerText.trim()});
                }
                return out;
            }"""
        )
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": "",
            "url": self.chat_url.format(id=sid),
            "created_at": "",
            "updated_at": "",
            "model": "",
            "messages": [
                {"role": m["role"], "content": m["content"], "sources": [], "ts": ""} for m in messages
            ],
            "extraction": {
                "source": "dom",
                "strategy": "ds-message 提取 + 滚动加载",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": 0,
            },
            "capture_errors": [],
        }


class YuanbaoAdapter(BaseAdapter):
    """元宝（yuanbao.tencent.com）归档适配器。DOM 版。

    实测（2026-12-16）：
    - 消息：**URL 直接打开 /chat/<id> 不渲染消息**（消息区空）——必须**点击
      侧边栏会话项**（a[href*=/chat/<id>]）才触发前端渲染
    - 消息 DOM：div.agent-chat__list__item--human（user）+ --ai（assistant
      AI 正文）；子元素 __content/__checkbox 是内容/复选框
    - AI 正文：**不在 detail API**（speechesV2 content 全占位"[未支持的
      消息类型]"）、**无 websocket**（用户指正：不是流式）——真实正文在 DOM
    - 列表：不主动拉 API（用户红线：数据巨多绝不碰全部）——DOM 侧边栏
      yb-recent-conv-list__item-name 收集

    **绝不并发**：调用方串行 + archive_page_delay_ms 慢速。
    """

    platform = "yuanbao"
    supported = True
    chat_url = "https://yuanbao.tencent.com/chat/{id}"

    _ITEM_HUMAN = '[class*="agent-chat__list__item--human"]'
    _ITEM_AI = '[class*="agent-chat__list__item--ai"]'
    _SIDE = '[class*="yb-recent-conv-list__item-name"]'

    async def _sid_to_title(self, page, sid: str) -> str:
        """v3/list（page_size 40 有限，不拉全）拿 sid 对应标题。"""
        try:
            return await page.evaluate(
                """async (args) => {
                    const [agent_id, sid] = args;
                    const r = await fetch('/api/user/agent/conversation/v3/list', {
                        method: 'POST', credentials: 'include',
                        headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({agent_id, page_size: 40, action: 1,
                                               last_replied_at: 0, top_time: 0})});
                    const j = await r.json();
                    const l = (j.data || {}).list || [];
                    for (const x of l) if (String(x.id) === sid) return x.title || '';
                    return '';
                }""",
                ["naQivTmsDa", sid],
            )
        except Exception:
            return ""

    async def _click_session(self, page, sid: str, title: str = "", timeout: float = 30.0) -> None:
        """滚动侧边栏 + 点击**目标标题**会话项（侧边栏无 sid 关联，标题是唯一键）。

        绝不兜底点其它会话（曾误点侧边栏首项，归档到别的会话正文）。
        """
        deadline = time.monotonic() + timeout
        clicked = False
        while time.monotonic() < deadline:
            if title:
                clicked = await page.evaluate(
                    """(title) => {
                        for (const el of document.querySelectorAll('[class*="yb-recent-conv-list__item-name"]')) {
                            if ((el.innerText || '').trim() === title) { el.click(); return true; }
                        }
                        return false;
                    }""",
                    title,
                )
            if clicked:
                break
            # 侧边栏懒加载——滚动触发
            await page.mouse.wheel(0, 1500)
            await asyncio.sleep(0.9)
        if not clicked:
            raise RuntimeError(f"平台 yuanbao 侧边栏未找到会话 {sid}（标题 {title!r}，不兜底点其它会话）")
        # 校验：URL 必须切到目标会话，否则拒绝提取
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if sid in page.url:
                break
            await asyncio.sleep(0.4)
        if sid not in page.url:
            raise RuntimeError(f"平台 yuanbao 点击后 URL 未切到会话 {sid}（当前 {page.url}）")
        # 等消息渲染（--human/--ai 出现）
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            n = await page.evaluate(
                "document.querySelectorAll('"
                + self._ITEM_AI
                + "').length + document.querySelectorAll('"
                + self._ITEM_HUMAN
                + "').length"
            )
            if n > 0:
                return
            await asyncio.sleep(0.8)

    async def list_sessions(self, page) -> list[dict]:
        """DOM 侧边栏 yb-recent-conv-list__item-name 收集（不主动 API 拉全）。"""
        out: list[dict] = []
        items = await page.evaluate(
            """() => {
                return Array.from(document.querySelectorAll('[class*="yb-recent-conv-list__item-name"]')).map(el => {
                    const a = el.closest('a[href]');
                    const m = a ? a.href.match(/\\/chat\\/([^/?]+)/) : null;
                    return {id: m ? m[1] : '', title: el.innerText?.trim() || ''};
                });
            }"""
        )
        for it in items:
            if it.get("id"):
                out.append({"id": it["id"], "title": it.get("title") or "", "created_at": ""})
        return out

    async def fetch_session(self, page, sid: str) -> dict:
        """v3/list 拿标题（sid→title，有限）→ 点击侧边栏标题 → 提取。

        侧边栏会话项无 sid 关联（标题 div）——必须标题匹配；goto/新 tab 会
        SPA 重载（侧边栏空）——不重导航。"""
        # sid → title（v3/list 有限拿，侧边栏标题是唯一点击键）
        title = await self._sid_to_title(page, sid)
        await self._click_session(page, sid, title)
        await page.wait_for_timeout(3000)
        messages = await page.evaluate(
            """() => {
                const out = [];
                for (const m of document.querySelectorAll('div.agent-chat__list__item')) {
                    const cls = m.className || '';
                    if (!cls.includes('--human') && !cls.includes('--ai')) continue;
                    const txt = (m.innerText || '').trim();
                    if (!txt) continue;
                    out.push({role: cls.includes('--human') ? 'user' : 'assistant', content: txt});
                }
                return out;
            }"""
        )
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": "",
            "url": self.chat_url.format(id=sid),
            "created_at": "",
            "updated_at": "",
            "model": "",
            "messages": [
                {"role": m["role"], "content": m["content"], "sources": [], "ts": ""} for m in messages
            ],
            "extraction": {
                "source": "dom",
                "strategy": "当前页侧边栏点击 + --human/--ai 提取",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": 0,
            },
            "capture_errors": [],
        }


class DoubaoAdapter(BaseAdapter):
    """豆包（doubao.com）归档适配器。DOM 版。

    实测（2026-12-16）：
    - 消息：user=rounded-g-send-msg-bubble（用户气泡）；assistant=消息块内
      container-*（AI 回答正文）——container-* 被 user/assistant 复用，
      区分靠**消息块**（user 块含 rounded-g-send-msg-bubble，assistant 块无）
    - 字节 API 加密（batch_get "不支持编码类型"）不可用——DOM 提取
    - 列表：不主动拉 API（用户红线：数据巨多绝不碰全部）——DOM 侧边栏
      a[href*=/chat/] 收集

    **绝不并发**：调用方串行 + archive_page_delay_ms 慢速。
    """

    platform = "doubao"
    supported = True
    chat_url = "https://www.doubao.com/chat/{id}"

    _USER = '[class*="rounded-g-send-msg-bubble"]'
    _AI = '[class*="container-fBOrXO"],[class*="container-enLQFx"]'
    _LIST = '[class*="message-list"]'

    async def list_sessions(self, page) -> list[dict]:
        """DOM 侧边栏 a[href*=/chat/] 收集（不主动 API 拉全）。"""
        out: dict[str, dict] = {}
        prev = -1
        stable = 0
        while stable < 3:
            current = await page.evaluate(
                """() => {
                    const seen = {};
                    for (const a of document.querySelectorAll('a[href]')) {
                        const m = a.href.match(/\\/chat\\/([0-9]+)/);
                        if (m) seen[m[1]] = {id: m[1], title: a.innerText?.trim() || a.textContent?.trim() || ''};
                    }
                    return seen;
                }"""
            )
            if len(current) > prev:
                out.update(current)
                prev = len(current)
                stable = 0
            else:
                stable += 1
            await page.mouse.wheel(0, 6000)
            await page.wait_for_timeout(1200)
        return list(out.values())

    async def fetch_session(self, page, sid: str) -> dict:
        """DOM 提取消息块（user=rounded-g-send-msg-bubble；assistant=container-* 无 user）。"""
        await page.goto(self.chat_url.format(id=sid), wait_until="domcontentloaded", timeout=45000)
        # 等消息渲染
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            n = await page.evaluate(f"document.querySelectorAll('{self._LIST}').length")
            if n > 0:
                break
            await asyncio.sleep(0.8)
        await page.wait_for_timeout(3000)
        messages = await page.evaluate(
            """() => {
                const out = [];
                // DOM 顺序遍历：user（气泡）→ assistant 段落（container-enLQFx）→
                // 合并相邻 assistant 段落（user 之间的段落 = 同一回答）
                const userSet = new Set();
                for (const u of document.querySelectorAll('[class*="rounded-g-send-msg-bubble"]')) {
                    const t = (u.innerText || '').trim();
                    if (t) userSet.add(t);
                }
                // 按 DOM 顺序收集 user/assistant 段落（enLQFx 内层正文）
                const items = [];
                const seenAi = new Set();
                for (const c of document.querySelectorAll('[class*="container-enLQFx"]')) {
                    const t = (c.innerText || '').trim();
                    if (!t) continue;
                    if (userSet.has(t)) { items.push({role: 'user', content: t}); continue; }
                    if (seenAi.has(t)) continue;
                    if (/下载豆包电脑版|在此处拖放文件|AI 生成可能有误/.test(t)) continue;
                    seenAi.add(t);
                    items.push({role: 'assistant', content: t});
                }
                // 合并相邻 assistant（同一回答段落）
                for (const it of items) {
                    if (it.role === 'assistant' && out.length && out[out.length - 1].role === 'assistant') {
                        out[out.length - 1].content += '\\n' + it.content;
                    } else {
                        out.push({role: it.role, content: it.content});
                    }
                }
                return out;
            }"""
        )
        return {
            "schema_version": SCHEMA_VERSION,
            "platform": self.platform,
            "session_id": sid,
            "title": "",
            "url": self.chat_url.format(id=sid),
            "created_at": "",
            "updated_at": "",
            "model": "",
            "messages": [
                {"role": m["role"], "content": m["content"], "sources": [], "ts": ""} for m in messages
            ],
            "extraction": {
                "source": "dom",
                "strategy": "消息块提取（user气泡+assistant container）",
                "complete": bool(messages),
                "message_count": len(messages),
                "source_count": 0,
            },
            "capture_errors": [],
        }


def _register_archive_adapters() -> None:
    """把归档适配器工厂登记进统一注册表（drivers 已在 platforms._bootstrap 登记过驱动）。"""
    from core.platforms import get_archive_adapter_factory, register_platform

    if get_archive_adapter_factory("metaso") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("metaso", AsyncWebDriver, MetasoAdapter, default=True)
    if get_archive_adapter_factory("sensetime") is None:
        from core.async_driver import SenseTimeDriver

        register_platform("sensetime", SenseTimeDriver, SenseTimeAdapter)
    if get_archive_adapter_factory("qwen_intl") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("qwen_intl", AsyncWebDriver, QwenAdapter)
    if get_archive_adapter_factory("qwen") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("qwen", AsyncWebDriver, QwenCNAdapter)
    if get_archive_adapter_factory("kimi") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("kimi", AsyncWebDriver, KimiAdapter)
    if get_archive_adapter_factory("zhipu") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("zhipu", AsyncWebDriver, ZhipuAdapter)
    if get_archive_adapter_factory("wenxin") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("wenxin", AsyncWebDriver, WenxinAdapter)
    if get_archive_adapter_factory("deepseek") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("deepseek", AsyncWebDriver, DeepSeekAdapter)
    if get_archive_adapter_factory("yuanbao") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("yuanbao", AsyncWebDriver, YuanbaoAdapter)
    if get_archive_adapter_factory("doubao") is None:
        from core.async_driver import AsyncWebDriver

        register_platform("doubao", AsyncWebDriver, DoubaoAdapter)


_register_archive_adapters()

# 商汤 DOM 版适配器（API 加密，改走 DOM 路线）


def get_adapter(platform: str) -> BaseAdapter:
    """取适配器；未探测的平台明确报错（不静默跳过）。

    mock 平台（key 以 "mock" 开头）懒注册：复用秘塔适配器逻辑（mock 站实现了
    秘塔同格式的归档 API），platform 名换成 mock key。这样 mock/e2e 环境
    不碰真上游即可跑完整归档流程（含页面内 fetch 新架构）。
    """
    a = _ADAPTERS.get(platform)
    if a is None:
        from core.platforms import get_archive_adapter_factory

        factory = get_archive_adapter_factory(platform)
        if factory is not None:
            a = factory()
            _ADAPTERS[platform] = a
    if a is None and platform.startswith("mock"):
        # chat_url 用 mock 平台自己的 url（否则记到 JSONL 的 url 是秘塔域名）
        try:
            base = get_provider(platform).url.rstrip("/")
            chat_url = f"{base}/chat/{{id}}"
        except Exception:
            chat_url = None
        a = MetasoAdapter(platform=platform, chat_url=chat_url)
        _ADAPTERS[platform] = a
    if a is None:
        raise KeyError(f"平台 {platform!r} 尚无归档适配器（已适配：{', '.join(_ADAPTERS)}）")
    return a


def supported_platforms() -> list[str]:
    return list(_ADAPTERS)


# ---------------------------------------------------------------------------
# 存储
# ---------------------------------------------------------------------------


def platform_dir(platform: str) -> Path:
    d = ARCHIVE_DIR / platform
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_file(platform: str) -> Path:
    return platform_dir(platform) / "state.json"


def _load_state(platform: str) -> dict:
    f = _state_file(platform)
    if not f.exists():
        return {"archived": {}, "failures": {}, "updated_at": 0}
    try:
        return read_json(f)
    except (OSError, json.JSONDecodeError):
        return {"archived": {}, "failures": {}, "updated_at": 0}


def _save_state(platform: str, st: dict) -> None:
    st["updated_at"] = time.time()
    write_json(_state_file(platform), st)


# ---- 用量统计（从运行时迁到归档：运行时零记账，归档落盘时算）----
USAGE_FILE = DATA_DIR / "usage.json"
_USAGE_LOCK = threading.Lock()
_CN_CHARS_PER_TOKEN = 1.0  # 汉字：1 字 = 1 token（官方 0.6 → 高估 67%）
_EN_CHARS_PER_TOKEN = 2.0  # 英文/标点/数字/空格：2 字 = 1 token（高估 67%+）


def estimate_tokens(text: str) -> int:
    """估算 token 数（高估口径，宁可多算不可漏算）。

    网页版上游不回传 usage，只能按字符估。汉字 1 字=1 token、其余 2 字=1 token。
    仅在**归档时**对已抓回的消息算，不在运行时记账（降低运行时开销与暴露面）。
    """
    if not text:
        return 0
    cn = sum(1 for c in text if "\u4e00" <= c <= "\u9fff" or "\u3400" <= c <= "\u4dbf")
    en = len(text) - cn
    return max(1, int(cn / _CN_CHARS_PER_TOKEN + en / _EN_CHARS_PER_TOKEN))


def _empty_usage() -> dict:
    return {"message_count": 0, "tokens_in": 0, "tokens_out": 0, "by_platform": {}}


def record_usage(platform: str, record: dict) -> None:
    """把一条归档记录的 token 估算累加进 usage.json（按 platform 分项 + 总账）。

    在归档落盘时调用（append_record），不在运行时。tokens_in = 所有 user 消息，
    tokens_out = 所有 assistant 回答（含思考 stages 文本）。
    写失败不抛（统计不该毁掉已抓到的数据）。
    """
    try:
        tokens_in = tokens_out = msgs = 0
        for m in record.get("messages") or []:
            msgs += 1
            content = m.get("content") or ""
            if m.get("role") == "user":
                tokens_in += estimate_tokens(str(content))
            else:
                tokens_out += estimate_tokens(str(content))
                # thinking stage：秘塔是 {type, text, ...} dict；商汤 DOM 路线是
                # [""] 占位空串（str）——兼容两种形状，不是 dict 就当裸文本估。
                for st in m.get("thinking") or []:
                    txt = st.get("text") if isinstance(st, dict) else str(st or "")
                    tokens_out += estimate_tokens(str(txt))
        if not msgs:
            return
        with _USAGE_LOCK:
            USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
            u = _empty_usage()
            if USAGE_FILE.exists():
                u = {**u, **read_json(USAGE_FILE)}
            u["message_count"] += msgs
            u["tokens_in"] += tokens_in
            u["tokens_out"] += tokens_out
            per = u["by_platform"].get(platform) or {"message_count": 0, "tokens_in": 0, "tokens_out": 0}
            per["message_count"] += msgs
            per["tokens_in"] += tokens_in
            per["tokens_out"] += tokens_out
            u["by_platform"][platform] = per
            write_json(USAGE_FILE, u)
    except Exception as e:
        _log_error(platform, f"用量统计失败: {e}")


def append_record(platform: str, record: dict) -> Path:
    """写一条归档记录：**每个会话一个文件**。

    目录 = 平台名（data/archive/<platform>/），文件名带日期 + 会话 id：
        data/archive/metaso/2026-12-09_2130687655048957953.json
    日期前缀让 ls 天然按时间排；session_id 保证唯一。

    写失败**不抛给调用方**（归档不该毁掉已经抓到的数据），但：
    记 errors.jsonl + 打印日志 + 计入失败计数。
    """
    day = time.strftime("%Y-%m-%d")
    sid = record.get("session_id") or "unknown"
    f = platform_dir(platform) / f"{day}_{sid}.json"
    try:
        with _WRITE_LOCK:
            write_json(f, record)
    except OSError as e:
        _log_error(platform, f"写入归档失败 {f}: {e}")
        raise
    record_usage(platform, record)  # 归档时统计用量（运行时不记账）
    return f


_WRITE_LOCK = threading.Lock()


def _log_error(platform: str, message: str) -> None:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    rec = {"ts": time.time(), "platform": platform, "error": message}
    try:
        with _WRITE_LOCK:
            append_jsonl(ERRORS_FILE, rec)
    except OSError:
        pass
    print(f"[archive] {platform}: {message}", flush=True)


def read_records(platform: str | None = None, limit: int = 200, query: str = "") -> list[dict]:
    """读归档记录（最新在前）。"""
    out: list[dict] = []
    dirs = (
        [platform_dir(platform)]
        if platform
        else [d for d in ARCHIVE_DIR.iterdir() if d.is_dir()]
        if ARCHIVE_DIR.exists()
        else []
    )
    files: list[Path] = []
    for d in dirs:
        files.extend(d.glob("*.json"))
    # 文件名带日期前缀（2026-12-09_<sid>.json），倒序 = 最新在前。
    # 排除 state.json / errors.jsonl（非会话记录）。
    for f in sorted(files, reverse=True):
        if f.name in ("state.json", "errors.jsonl"):
            continue
        try:
            rec: dict = read_json(f)
        except (json.JSONDecodeError, OSError):
            continue
        # 会话记录必须带 schema_version + session_id（state.json 没有）
        if not isinstance(rec, dict) or "session_id" not in rec:
            continue
        if query and query not in json.dumps(rec, ensure_ascii=False):
            continue
        out.append(rec)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# 归档任务
# ---------------------------------------------------------------------------


@dataclass
class ArchiveJob:
    job_id: str
    platform: str
    limit: int
    status: str = "running"  # running / done / failed
    stage: str = ""  # 当前阶段（定位卡点）
    total: int = 0
    done: int = 0
    skipped: int = 0
    failed: int = 0
    current: str = ""
    started_at: float = field(default_factory=time.time)
    finished_at: float = 0.0
    error: str = ""

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.__dict__.items()}
        d["elapsed"] = round((self.finished_at or time.time()) - self.started_at, 1)
        return d


_JOBS: dict[str, ArchiveJob] = {}
_JOB_LOCK = threading.Lock()
_TASKS: set = set()  # 持有 task 引用，否则会被 GC（导致任务静默消失）


def archive_start(platform: str, limit: int = 0) -> dict:
    """启动归档（后台任务，立即返回）。

    闸门在这里获取（同步）：有问答/登录检测在跑 → 直接抛 TaskGateError，
    不排队、不静默等待。
    **浏览器还在跑 → 拒绝**：归档与浏览器服务互斥，profile 不能共用。
    """
    get_adapter(platform)  # 未适配的平台在这里明确报错
    # 检测浏览器是否还在跑（profile 冲突）
    from core.hub import BrowserHub

    hub = BrowserHub.instance()
    if hub._alive():
        raise TaskGateError("浏览器服务还在跑，请先停服务（释放 profile）再归档。")
    import uuid

    job_id = uuid.uuid4().hex[:12]
    gate.acquire_archive(job_id)  # 与问答/登录检测互斥
    try:
        job = ArchiveJob(job_id=job_id, platform=platform, limit=int(limit))
        with _JOB_LOCK:
            _JOBS[job_id] = job
        task = asyncio.create_task(_run_job(job))
        _TASKS.add(task)
        task.add_done_callback(_TASKS.discard)
    except Exception:
        gate.release_archive()
        raise
    return {"job_id": job_id, "platform": platform}


async def _run_job(job: ArchiveJob) -> None:
    # 归档用独立 Playwright 实例（不复用 hub 的 context）——
    # archive_start 已检测「浏览器服务还在跑就拒绝」，到这里 hub 必然没起，
    # 直接起独立 context（复用同一 profile 登录态，服务停了所以无冲突）。
    try:
        await _run_job_inner(job)
    except Exception as e:
        # 启动类失败（浏览器没装/被占等）也必须写进 job——不能让任务静默卡 running。
        job.status = "failed"
        job.error = f"{type(e).__name__}: {e}"
        job.finished_at = time.time()
        _log_error(job.platform, f"归档启动失败: {job.error}")
    finally:
        gate.release_archive()


async def _run_job_inner(job: ArchiveJob) -> None:
    from playwright.async_api import async_playwright

    from core.browser import channel
    from core.config import get_headless, get_provider, profile_dir

    get_provider(job.platform)
    pdir = str(profile_dir())
    pw = await async_playwright().start()
    ctx = None
    try:
        ctx = await pw.chromium.launch_persistent_context(
            **persistent_context_kwargs(
                user_data_dir=pdir,
                channel=channel(),  # 统一走 browser.channel()，不许 headless→None 私货
                headless=get_headless(),
            ),
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await _run_job_locked(job, page)
    finally:
        if ctx is not None:
            try:
                await ctx.close()
            except Exception:
                pass
        await pw.stop()


async def _run_job_locked(job: ArchiveJob, page) -> None:
    adapter = get_adapter(job.platform)
    state = _load_state(job.platform)
    try:
        job.stage = "iter_sessions"
        # page 由 _run_job 传入（独立 Playwright 实例，复用 profile 登录态）
        provider = get_provider(job.platform)
        # 导航到平台首页
        await page.goto(provider.url, wait_until="domcontentloaded", timeout=45000)

        # 统一契约：消费适配器迭代器（流式），一边抓一边落盘（中断可续）
        gen = adapter.iter_sessions(page)
        job.stage = "iter_sessions"
        async for rec in gen:
            sid = rec.get("session_id", "")
            if not sid or sid in state.get("archived", {}):
                continue  # 增量去重：已归档的跳过
            job.total += 1
            job.current = sid
            try:
                append_record(job.platform, rec)
                state.setdefault("archived", {})[sid] = {
                    "archived_at": time.time(),
                    "title": (rec.get("title") or "")[:80],
                }
                state.get("failures", {}).pop(sid, None)
                _save_state(job.platform, state)
                job.done += 1
            except Exception as e:
                job.failed += 1
                state.setdefault("failures", {})[sid] = {"error": f"{type(e).__name__}: {e}", "ts": time.time()}
                _save_state(job.platform, state)
                _log_error(job.platform, f"会话 {sid} 归档失败: {e}")

            if job.limit and job.done >= job.limit:
                break
            # 归档慢速：每个会话提取之间固定等待（绝不并发打，串行 + 间隔）。
            # 数据巨多/怕风控时调大 archive_page_delay_ms。
            delay = get_archive_delay() / 1000.0
            if delay > 0:
                await asyncio.sleep(delay)
        job.status = "done"
    except Exception as e:
        job.status = "failed"
        job.error = f"{type(e).__name__}: {e}"
        _log_error(job.platform, f"归档任务失败: {e}")
    finally:
        job.finished_at = time.time()


def archive_status(job_id: str = "") -> dict:
    with _JOB_LOCK:
        if job_id:
            j = _JOBS.get(job_id)
            return j.as_dict() if j else {"error": f"未知任务 {job_id}"}
        jobs = sorted(_JOBS.values(), key=lambda j: j.started_at, reverse=True)
        return {"jobs": [j.as_dict() for j in jobs[:10]]}


def archive_export(platform: str = "", fmt: str = "jsonl") -> str:
    """导出归档。fmt: jsonl | json"""
    recs = read_records(platform=platform or None, limit=10**9)
    if fmt == "json":
        return json.dumps(recs, ensure_ascii=False, indent=2)
    return "\n".join(json.dumps(r, ensure_ascii=False) for r in recs)
