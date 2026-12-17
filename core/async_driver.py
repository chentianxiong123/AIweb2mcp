"""async 版选择器驱动：同 driver.py 逻辑，但配合 async page（BrowserHub 用）。

与 driver.py 一一对应，区别仅在 await。用于常驻浏览器多 page 并发场景。
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import time

from playwright.async_api import Locator, Page

from core import sysapi
from core.config import Provider, get_typing, selector_candidates
from core.driver import (
    CAPTCHA_SELECTORS,
    CAPTCHA_WAIT,
    FALLBACK_STABLE,
    STABLE_ROUNDS,
    CaptchaError,
    SelectorError,
    SessionLostError,
    UploadError,
)
from core.platform import IS_MACOS
from core.selectors_sensetime import (
    MODEL_TEXT,
    MSG_CONTAINER,
    STOP_INDICATOR,
    UPLOAD_CHIP,
    UPLOAD_CLOSE,
    USER_QUESTION,
)
from core.sensetime_sidebar import HIST_ITEM as _SIDEBAR_HIST_ITEM
from core.sensetime_sidebar import ensure_side_open as _sidebar_ensure_open
from core.sensetime_sidebar import visible_titles as _sidebar_visible_titles
from core.waiting import POLL_DELAY
from core.waiting import settle as _settle
from core.waiting import wait_until as _wait_until

# 事件驱动等待：wait_for_function 默认按 rAF（~16ms）在浏览器内推进状态机。
# 不用 MutationObserver：它只在 DOM 变化时触发，最后一次回答写入后无更多变化，
# 稳定计数会卡在 0（实测超时 60s）。
_OBSERVER_INIT_JS = r"""([msgSel, genSel, needStable, excludeSel, prompt,
                           captchaCss, captchaTexts, promptNorm, userSel, ansSel, doneText]) => {
  window.__wait_cfg = {msgSel, genSel, needStable, excludeSel, prompt,
                       captchaCss, captchaTexts, promptNorm, userSel, ansSel, doneText};
  window.__wait_state = {last: '', stable: 0, sawGen: false, done: false, sig: '',
                         baselineCount: -1, sawPrompt: false, baselineLast: ''};
}"""

_OBSERVER_TICK_JS = r"""() => {
  const c = window.__wait_cfg, st = window.__wait_state;
  if (!c || !st) return false;
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  // 验证码优先：命中就立刻返回，让 Python 侧处理（抛错/通知人工）
  const visible = e => { const s = getComputedStyle(e);
    return s.display !== 'none' && s.visibility !== 'hidden' && e.offsetParent !== null; };
  if (c.captchaCss) {
    for (const e of document.querySelectorAll(c.captchaCss)) {
      if (visible(e)) return 'captcha';
    }
  }
  if (c.captchaTexts && c.captchaTexts.length) {
    const body = norm(document.body ? document.body.innerText : '');
    if (c.captchaTexts.some(t => body.includes(t))) return 'captcha';
  }
  // msgSel 为空（平台未配 message_list_selector）时不查询：querySelectorAll("") 会抛
  // SyntaxError。返回 false 让上层按「配置缺失」明确报错，而不是 JS 崩。
  if (!c.msgSel) return false;
  const nodes = [...document.querySelectorAll(c.msgSel)];
  // 有 answer_selector 时以回答卡为节点域（每轮一张卡，如千问）：基线按卡计数，
  // 旧卡永不冒充本轮。无 ansSel 才用消息容器节点（商汤/秘塔原逻辑不变）。
  const ansNodes = c.ansSel ? [...document.querySelectorAll(c.ansSel)] : [];
  // 只留可见节点：智谱每轮两个 markdown-body——思考块（宽度0、折叠隐藏）与正式回答，
  // 隐藏的思考块不算回答（否则完成判定/提取会拿到思考过程或上一轮答案）。
  const visAns = ansNodes.filter(e => e.offsetWidth > 0 && e.offsetHeight > 0
    && getComputedStyle(e).display !== 'none' && getComputedStyle(e).visibility !== 'hidden');
  const countNodes = visAns.length ? visAns : (ansNodes.length ? ansNodes : nodes);
  const normPrompt = s => (s || '').replace(/\s+/g, ' ').trim();
  // 发送确认（防旧答案冒充）：先在用户区看到本轮 prompt，才允许判完成。
  // promptNorm 以本轮完整 prompt 为准（Python 侧 normalize 后传入，Enter 落库后才匹配）。
  // 基线取“本轮开始回答时的节点数”：prompt 落库后节点数不再变，回答节点是其后新增的。
  // 注意：商汤 assistant 节点可能是流式追加文本而非新增节点——若基线后无新节点，
  // 最后节点本身就是本轮回答（文本相对 prompt 之后的内容），此时旧逻辑
  // “看最后一个节点”成立；但必须 sawPrompt 已真且 sawGen 或文本已变，才算本轮。
  if (!st.sawPrompt && c.promptNorm) {
    // 有 userSel（商汤）：用户区精确匹配；无 userSel（通用驱动：秘塔/mock）：
    // 消息区任意节点包含 prompt 即视为落库（无新配置字段，语义同源）。
    const hit = c.userSel
      ? [...document.querySelectorAll(c.userSel)]
          .find(e => normPrompt(e.innerText) === c.promptNorm)
      : null;
    if (c.userSel) {
      if (!hit) return false;  // 本轮还没进会话：继续等，绝不拿旧节点判稳
      // DOM 锚定：记下本轮 prompt 节点，本轮回答 = 该节点之后的回答节点。
      // 跨轮不串（旧卡在锚点之前）、同卡流式也在锚点之后（千问/Kimi/mock）。
      st.anchor = hit;
    } else {
      // 无 userSel（通用驱动）：消息区任意节点包含 prompt 即视为落库
      if (!nodes.some(e => normPrompt(e.innerText).includes(c.promptNorm))) return false;
    }
    st.sawPrompt = true;
    // 基线必须取回答节点出现之前的节点数。首次 tick 可能迟到（回答已 +1 节点）：
    // 此时最后一个节点就是本轮回答，基线回退一格，fresh 含该节点；
    // baselineLast 记基线前最后节点文本，用于“无新节点流式同节点”时的变化判定。
    // 新会话首答时 nodes 只有本轮 1 个节点：基线 0，fresh=[该节点]，正确。
    // 有 ansSel 时基线按回答卡计数（countNodes），否则按消息节点——同一套回退。
    // 基线按节点数记录（非锚定模式的兜底）。DOM 锚定模式（userSel 命中且
    // 平台按卡追加）下不用它——锚定直接圈出“prompt 之后的回答节点”。
    st.baselineCount = Math.max(0, countNodes.length - 1);
    st.baselineLast = st.baselineCount > 0
      ? normPrompt(countNodes[st.baselineCount - 1].innerText) : '';
    // 完成文本基线快照：落库这一刻的 body 全量，只快照一次，后续帧绝不更新
    // （每帧更新会让 grew 永远为假，完成信号永不命中——Kimi 超时实测根因）。
    st.baselineBody = norm(document.body.innerText || '');
    st.stable = 0; st.last = ''; st.sawGen = false;
    // 落到下面统一判定（不要 return，让本帧也参与稳定计数）
  }
  if (!st.sawPrompt) return false;
  // 锚定模式：回答域 = prompt 节点之后的**可见**回答节点。隐藏的思考块不算
  //（智谱思考块宽度 0）。可见本轮回答还没挂上时一律继续等——绝不回退到隐藏
  // 思考块（会立刻判完成并提取上一轮答案，实测串轮）。
  const anchorPool = c.ansSel ? visAns : (ansNodes.length ? ansNodes : nodes);
  const freshPool = anchorPool.length ? anchorPool : (c.ansSel ? visAns : nodes);
  let fresh = null;
  if (st.anchor) {
    // 锚定模式：只取 prompt 节点之后的回答节点（DOCUMENT_POSITION_FOLLOWING=4）。
    // 本轮卡还没挂上时一律继续等——绝不把上一轮卡当本轮（Kimi 串轮实测根因）。
    fresh = freshPool.filter(n => (st.anchor.compareDocumentPosition(n) & 4));
    if (!fresh.length) return false;
  } else {
    fresh = freshPool.slice(Math.max(0, st.baselineCount));
  }
  const lastNode = fresh.length ? fresh[fresh.length - 1] : freshPool[freshPool.length - 1];
  let parts = [];
  fresh.forEach(n => {
    const x = n.cloneNode(true);
    if (c.excludeSel) x.querySelectorAll(c.excludeSel).forEach(e => e.remove());
    parts.push(norm(x.innerText));
  });
  const t = parts.join(' | ');
  // 必须以「最后一个消息节点」为准（与 _messages_text/last_message_only 一致）。
  // 多轮续接时页面有旧答案+新答案，拼接全部会让旧答案稳定就误判完成，
  // 而最后节点其实是空的 → _messages_text 拿到空文本。
  const lastText = lastNode ? norm((() => { const x = lastNode.cloneNode(true);
    if (c.excludeSel) x.querySelectorAll(c.excludeSel).forEach(e => e.remove());
    return x.innerText; })()) : '';
  if (t && norm(t) === norm(c.prompt)) return false;
  if (!lastText) return false;  // 最后节点空 = 新回答还没出来
  // 完成文本信号（Kimi「思考已完成」）：只认 fresh 卡片文本里包含完成文本。
  // 旧轮次的完成文本躺在 body 里，body 差分判法必误触发（实测返回上一轮答案），已删。
  // 卡外状态文本不在 fresh 内时靠下方文本稳定判稳（流式停写 + needStable 轮）。
  if (c.doneText) {
    const freshJoined = fresh.map(n => norm(n.innerText)).join(' | ');
    if (freshJoined.includes(c.doneText)) { st.done = true; return 'done'; }
  }
  // 占位文本（思考中/正在执行）：新卡刚挂、答案未出，绝不判稳。
  if (/^(思考中|正在思考|正在执行|生成中)/.test(lastText)) { st.stable = 0; st.last = lastText; return false; }
  let gen = false;
  if (c.genSel) {
    for (const e of document.querySelectorAll(c.genSel)) {
      const s = getComputedStyle(e);
      if (s.display !== 'none' && s.visibility !== 'hidden' && e.offsetParent !== null) { gen = true; break; }
    }
  }
  if (gen) { st.sawGen = true; st.stable = 0; st.last = lastText; return false; }
  // 无新节点（流式追加同节点）时：必须先见过生成信号，或文本相对 prompt 落库时已变，
  // 否则最后节点还是旧答案，绝不判完成。
  const isFreshNode = fresh.length > 0;
  const changedSinceBaseline = lastText !== (st.baselineLast || '');
  if (!isFreshNode && !st.sawGen && !changedSinceBaseline) return false;
  if (lastText === st.last && lastText) st.stable++; else { st.stable = 0; st.last = lastText; }
  // 见过生成信号也必须连续稳定 needStable 轮才完成：信号消失那一刻正文往往
  // 刚开始写（智谱 loading 消失→正式回答渲染有数秒间隔），1 轮即判完成会
  // 截断答案（实测只拿到「下水前的」）。
  const need = c.needStable;
  if (lastText && st.stable >= need) st.done = true;
  return st.done ? 'done' : false;
}"""

# MutationObserver + debounce：只在 DOM 变化时重算，安静后判定完成。
# 长上下文友好：流式 chunk 期间每次变化读一次（必要），安静后只读一次确认，
# 不再是 Python 每 50ms 空转读全量文本。
# tickSrc：把 tick 函数源码传进来，Promise 内重建它。
_WAIT_PROMISE_JS = r"""([timeoutMs, tickSrc, needStable]) => new Promise((resolve) => {
  const c = window.__wait_cfg, st = window.__wait_state;
  if (!c || !st) { resolve('timeout'); return; }
  const tick = eval('(' + tickSrc + ')');
  let debounce = null, quiet = null, finished = false, idleTimer = null;
  const finish = (v) => { if (finished) return; finished = true;
    if (debounce) clearTimeout(debounce);
    if (quiet) clearTimeout(quiet);
    if (idleTimer) clearTimeout(idleTimer);
    obs.disconnect(); resolve(v); };
  // 空闲超时：**有动作（DOM 真实变化）就重置计时**，连续无动作超过
  // timeoutMs 才判超时。模型生成慢但只要还在输出（DOM 变化）就不被绝对
  // 超时卡死；完全无响应（页面死/模型卡）才到点超时。
  const resetIdle = () => {
    if (idleTimer) clearTimeout(idleTimer);
    idleTimer = setTimeout(() => finish('timeout'), timeoutMs);
  };
  // 安静窗口：debounce 后再等 needStable×120ms 无新变化 → 重读一次确认完成
  const onQuiet = () => {
    // 安静后连 tick needStable 次，推进 tick 内部的稳定计数（文本未变则累加）
    let s = false;
    for (let i = 0; i < needStable; i++) { s = tick(); if (s === 'captcha') break; }
    if (s === 'captcha') finish('captcha');
    else if (s === 'done') finish('done');
    // 注意：onQuiet 的重读**不是真实动作**，不重置空闲计时——
    // 否则安静窗口会永远续命，永远不超时。
  };
  const onChange = () => {
    if (debounce) clearTimeout(debounce);
    if (quiet) clearTimeout(quiet);
    // 先 tick 一次（captcha 优先 + 更新状态）
    const s = tick();
    if (s === 'captcha') { finish('captcha'); return; }
    if (s === 'done') { finish('done'); return; }
    // DOM 真实变化 = 有动作 → 重置空闲超时（生成还在进行）
    resetIdle();
    // DOM 还在变 → 重新排安静窗口
    debounce = setTimeout(() => {
      quiet = setTimeout(onQuiet, Math.max(120, needStable * 120));
    }, 120);
  };
  const obs = new MutationObserver(onChange);
  obs.observe(document.body || document.documentElement,
              {subtree: true, childList: true, characterData: true});
  onChange();  // 立即判一次（可能已完成）
  resetIdle();  // 启动空闲计时（之后每次 DOM 变化重置）
});
"""


# ---- 全局输入锁（跨页面的鼠标/键盘是浏览器全局状态）----
# CDP `Input.dispatchMouseEvent` 走的是**浏览器级**输入管道：
#   ① 鼠标位置是全局的 → 两个页面同时发会互相覆盖
#   ② 后台 tab 的输入事件会被挂起（实测轨迹段从 0.2s 拖到 12.6s）
# 所以：模拟点击必须**全局串行**，且期间把目标页 bring_to_front。
# 只锁「拟人点击」这一小段（~0.3s），其余（等回答/打字/抓思考区）照常并发。
class _ReentrantLock:
    """可重入 asyncio 锁：同一 task 内多次进入不互斥（send 外层包锁 +
    _human_click 内层也锁，不嵌套死锁）。跨 task 真互斥——秘塔/商汤
    并发时，浏览器级输入（CDP 鼠标/键盘）全局串行，防互相覆盖坐标。"""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._owner: asyncio.Task | None = None
        self._count = 0

    async def __aenter__(self) -> _ReentrantLock:
        if self._owner is asyncio.current_task():
            self._count += 1
            return self
        await self._lock.acquire()
        self._owner = asyncio.current_task()
        self._count = 1
        return self

    async def __aexit__(self, *exc) -> None:
        if self._owner is asyncio.current_task():
            self._count -= 1
            if self._count == 0:
                self._owner = None
                self._lock.release()


_input_lock: _ReentrantLock | None = None


def _input_guard() -> _ReentrantLock:
    """惰性创建可重入 input 锁（避免 import 时绑定到别的 event loop）。"""
    global _input_lock
    if _input_lock is None:
        _input_lock = _ReentrantLock()
    return _input_lock


class AsyncWebDriver:
    #: 该平台的会话能否用 URL 定位（URL 带会话 id）。
    #: 为 False 的平台（如商汤：URL 恒为根路径、无 id）改由 cid 承载会话标识
    #: （商汤 cid = 侧边栏会话标题），主流程不特例。
    session_by_url: bool = True

    def __init__(self, page: Page, provider: Provider, headless: bool = False) -> None:
        self.page = page
        self.p = provider
        self.headless = headless

    # -- 输入框 --------------------------------------------------------

    async def pick_input(self) -> Locator | None:
        sels = selector_candidates(self.p.input_selector) + ['[contenteditable="true"]', '[role="textbox"]', "textarea"]
        seen: set[str] = set()
        for sel in sels:
            if sel in seen:
                continue
            seen.add(sel)
            loc = self.page.locator(sel)
            count = await loc.count()
            if count == 0:
                continue
            for i in range(min(count, 15)):
                c = loc.nth(i)
                try:
                    if await c.is_visible():
                        return c
                except Exception:
                    continue
            if self.p.pick_largest_input and count > 1:
                return await self._largest(loc)
            return loc.first
        return None

    async def _largest(self, loc: Locator) -> Locator:
        best, area = 0, -1
        for i in range(await loc.count()):
            box = await loc.nth(i).evaluate("el => {const r = el.getBoundingClientRect(); return r.width * r.height}")
            if box > area:
                best, area = i, box
        return loc.nth(best)

    async def _first_present(self, selectors: list[str]):
        """逐个试候选 selector，返回第一个可见命中的 Locator（都不中返回 None）。

        抗平台改版：配置可给多个候选（数组/分号分隔），一个变体挂了退下一个。
        """
        for sel in selectors:
            loc = self.page.locator(sel)
            try:
                count = await loc.count()
            except Exception:
                continue
            if count == 0:
                continue
            c = loc.first
            try:
                if await c.is_visible():
                    return c
            except Exception:
                continue
        return None

    # -- 会话操作 ------------------------------------------------------

    async def new_chat(self) -> None:
        if not self.p.open_new_chat:
            return
        cfg = self.p.new_chat or {}
        # ① CSS 定位（最稳）——以前只有 qwen_intl 配了 new_chat_selector，
        #    但代码根本不读它（死字段）→ qwen_intl 只能靠空文案/快捷键。
        sel = str(cfg.get("selector") or "")
        if sel:
            try:
                loc = self.page.locator(sel).first
                if await loc.count() > 0 and await loc.is_visible():
                    await self._human_click(loc)
                    await self._wait_input_ready()
                    return
            except Exception:
                pass
        # ② 按钮文案包含匹配（商汤等按钮带图标/空格，exact=True 匹配不到）
        text = str(cfg.get("text") or "")
        if text:
            try:
                btn = self.page.get_by_text(text, exact=False).first
                if await btn.count() > 0:
                    await self._human_click(btn)
                    await self._wait_input_ready()
                    return
            except Exception:
                pass
        # ③ 键盘快捷键兜底（macOS 的 Command 在 Playwright 里是 Meta）
        shortcut = str(cfg.get("shortcut") or "")
        if not shortcut:
            raise SelectorError(
                f"平台 {self.p.key} 新对话入口未配置（new_chat.selector/text/shortcut 全空）"
            )
        try:
            if IS_MACOS and shortcut.startswith("Control+"):
                shortcut = "Meta+" + shortcut[len("Control+") :]
            await self.page.keyboard.press(shortcut)
            await self._wait_input_ready()
        except Exception as exc:
            raise SelectorError(f"平台 {self.p.key} 新对话失败（shortcut={shortcut!r}）") from exc

    async def _wait_input_ready(self) -> None:
        """新对话页就绪的**事件驱动**等待：等聊天输入框重新可见可输入。

        取代旧的固定 wait_for_timeout(2000)——那是猜时间，网慢不够/网快浪费。
        输入框可见+可输入 = 新对话页就绪的可靠特征，与网速无关。
        等不到就抛 SelectorError（开不出新会话必须说清，禁止吞掉后在旧会话里
        偷发提问——续接第一）。
        """
        box = await self.pick_input()
        if box is None:
            raise SelectorError(f"平台 {self.p.key} 新对话后未找到聊天输入框（selector={self.p.input_selector!r}）")
        try:
            await box.wait_for(state="visible", timeout=10000)
            await _wait_until(lambda: box.is_enabled(), timeout=5.0, stage="等输入框可用")
        except Exception as exc:
            raise SelectorError(f"平台 {self.p.key} 新对话后输入框未就绪（URL={self.page.url!r}）") from exc

    async def _dismiss_overlays(self, box: Locator) -> None:
        """点击输入框前先清掉遮挡它的浮层（下拉菜单/气泡/遮罩）。

        文心实测：工具栏「更多」菜单（.more-dropdown-menu）自动弹出后盖住
        #chat-textarea，Playwright 点击报 "subtree intercepts pointer events"，
        30s 超时。这里按平台无关方式处理：
          ① 若输入框中心点被「可见且非输入框祖先」的元素占住 → 判定被挡；
          ② 按 Escape（关下拉），再点页面左上空白（关遮罩）；
          ③ 复检，仍被挡才抛错（不静默强点）。
        """
        try:
            bb = await box.bounding_box()
        except Exception:
            return
        if not bb:
            return
        tx, ty = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
        # 遮挡判定：只有**明确浮层特征**的可见元素盖在输入框点上才算被挡。
        # 不能只看“点到的不是输入框”——豆包编辑器输入框中心常被自己的兄弟节点
        # （is-editor-empty 之类）覆盖，那是正常结构不是浮层（实测误报）。
        blocker_js = """([x, y]) => {
          const el = document.elementFromPoint(x, y);
          if (!el) return '';
          const inp = document.querySelector('textarea, input, [contenteditable="true"]');
          if (inp && (inp === el || inp.contains(el) || el.contains(inp))) return '';
          const cs = getComputedStyle(el);
          if (cs.display === 'none' || cs.visibility === 'hidden') return '';
          const cls = (el.className && el.className.toString ? el.className.toString() : '');
          const overlay = /dropdown|modal|overlay|popover|menu|popup|drawer|mask|pop/i.test(cls)
            || el.getAttribute('role') === 'dialog' || el.getAttribute('role') === 'menu';
          if (!overlay) return '';
          return (cls || el.tagName).slice(0, 80);
        }"""
        for _ in range(3):
            blocker = await self.page.evaluate(blocker_js, [tx, ty])
            if not blocker:
                return
            try:
                await self.page.keyboard.press("Escape")
            except Exception:
                pass
            try:
                await self.page.mouse.click(4, 4)
            except Exception:
                pass
            await asyncio.sleep(0.4)
        # 复检：还挡着就明确报错
        still = await self.page.evaluate(blocker_js, [tx, ty])
        if still:
            raise RuntimeError(f"输入框被浮层遮挡且无法关闭: {still!r}")

    async def _human_click(self, box: Locator) -> None:
        """拟人点击：CDP 缓动+微抖轨迹（纯合成，不碰系统鼠标）。

        **必须全局串行**：CDP 输入走浏览器级管道，鼠标位置是全局状态，
        且后台 tab 的输入事件会被挂起。所以：
          ① 拿全局 input 锁（跨平台也只有一把）
          ② 把目标页 bring_to_front（否则自己的输入事件也会被挂起）
          ③ 发完轨迹再普通点击
        锁只覆盖这一小段（~0.3s），不影响跨平台并发。
        """
        async with _input_guard():
            try:
                await self.page.bring_to_front()
                bb = await box.bounding_box()
                if not bb:
                    await box.click()
                    return
                tx = bb["x"] + bb["width"] / 2
                ty = bb["y"] + bb["height"] / 2
                cdp = await self.page.context.new_cdp_session(self.page)
                x, y = tx + random.randint(-120, 120), ty + random.randint(-80, 80)
                steps = random.randint(12, 22)
                for i in range(1, steps + 1):
                    t = i / steps
                    ease = 1 - (1 - t) ** 3
                    cx = x + (tx - x) * ease + random.uniform(-1.5, 1.5)
                    cy = y + (ty - y) * ease + random.uniform(-1.5, 1.5)
                    await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": cx, "y": cy})
                    await asyncio.sleep(random.uniform(0.008, 0.02))
                await cdp.send("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": tx, "y": ty})
            except Exception:
                pass
            try:
                await box.click(timeout=8000)
            except Exception:
                # Playwright actionability 卡住（实测 doubao：侧边栏祖先
                # div[aria-disabled="true"] → Playwright 判整棵子树 disabled，
                # box.click() 无限等 → 30s 超时）。拟人轨迹已经走到目标坐标，
                # 这里用 CDP 在**同一坐标**派发真实鼠标按下/抬起（不瞬移）。
                try:
                    await box.scroll_into_view_if_needed(timeout=3000)
                    bb = await box.bounding_box()
                    if bb:
                        tx = bb["x"] + bb["width"] / 2
                        ty = bb["y"] + bb["height"] / 2
                        cdp = await self.page.context.new_cdp_session(self.page)
                        await cdp.send(
                            "Input.dispatchMouseEvent",
                            {"type": "mousePressed", "x": tx, "y": ty, "button": "left", "clickCount": 1},
                        )
                        await asyncio.sleep(random.uniform(0.03, 0.08))
                        await cdp.send(
                            "Input.dispatchMouseEvent",
                            {"type": "mouseReleased", "x": tx, "y": ty, "button": "left", "clickCount": 1},
                        )
                except Exception:
                    pass

    async def set_model(self, model: str | None) -> None:
        """切换平台模型/模式（秘塔：简洁/深入；无配置则跳过）。"""
        if not model:
            return
        models = self.p.models
        if not models:
            return
        selector = models.get("selector", "").format(model=model)
        if not selector:
            return
        item_sel = (models.get("item_selector") or "").format(model=model)
        # 两步（下拉型，如 qwen_intl/商汤）：点开 selector → 点 item_selector 项
        if item_sel:
            # 已是目标模型就跳过（避免点开下拉干扰当前会话）
            cur = self.page.locator(MODEL_TEXT).first
            if await cur.count() > 0 and model in (await cur.inner_text()):
                return
            item = self.page.locator(f"{item_sel}:has-text('{model}')").first
            # 注意：locator.count() **把隐藏元素也算命中**——必须查 is_visible()
            if await item.count() > 0 and await item.is_visible():
                # 下拉已开且目标项可见 → 直接选
                async with _input_guard():
                    await self._human_click(item)
                    await _settle(self.page, 600)
                return
            # 下拉已开但看不到目标项 → 目标档不在列表里（别乱点开关）
            first_item = self.page.locator(item_sel).first
            if await first_item.count() > 0 and await first_item.is_visible():
                raise SelectorError(
                    f"平台 {self.p.key} 模型下拉已开，但列表里没有「{model}」: {item_sel!r}"
                )
            # 下拉关着 → 点开（开关式：点一次开、再点关）
            drop = self.page.locator(selector).first
            if await drop.count() == 0:
                raise SelectorError(f"平台 {self.p.key} 模型下拉未出现: {selector!r}")
            async with _input_guard():
                await self._human_click(drop)
                await _settle(self.page, 400)
                # 事件驱动等目标项**可见**（渲染有动画）
                try:
                    await item.wait_for(state="visible", timeout=8000)
                except Exception as exc:
                    raise SelectorError(
                        f"平台 {self.p.key} 未找到模型项「{model}」: {item_sel!r}"
                    ) from exc
                await self._human_click(item)
                await _settle(self.page, 600)
            return
        # 事件驱动等模型选择器出现（页面渲染），不再立即 count 猜（会误判）
        try:
            await self.page.wait_for_selector(selector, timeout=8000)
        except Exception as exc:
            raise SelectorError(f"平台 {self.p.key} 未找到模型「{model}」的切换元素: {selector!r}") from exc
        tab = self.page.locator(selector).first
        # 禁止瞬移：走拟人轨迹点击（自带全局锁）
        await self._human_click(tab)
        await _settle(self.page, 600)

    async def set_options(self, options: dict | None) -> None:
        """切换选型维度（默认实现只处理 type=single 单选范围；toggle 由子类自理）。

        维度语义：options={维度名: 目标值}。single 维度内互斥，点选项即生效；
        toggle 维度基类不处理（商汤子类自己点击开关）。无配置/未传 = 跳过。

        **状态感知（续接安全）**：先读当前选中值，等于目标就跳过（幂等）；
        控件不在页面（如会话页无搜索范围下拉）→ 跳过不报错——搜索范围是
        搜索框级控件，进会话页本就不需要重设，且默认值（全网）是安全的。
        控件存在但目标值点不到 → 明确报错（不静默）。
        """
        if not options:
            return
        opt_cfg = self.p.options or {}
        for name, val in options.items():
            cfg = opt_cfg.get(name) or {}
            if (cfg.get("type") or "toggle") != "single":
                continue  # toggle 由子类处理，基类跳过
            open_sel = cfg.get("selector") or ""
            item_tpl = cfg.get("item_selector") or ""
            if not open_sel or not item_tpl:
                raise SelectorError(f"平台 {self.p.key} 选型「{name}」未配 selector/item_selector")
            item_sel = item_tpl.format(value=val)
            # 控件不在当前页面（会话页无搜索范围下拉）→ 跳过（默认值安全，不重设）
            if await self.page.locator(open_sel).count() == 0:
                continue
            # 状态感知：读当前选中值，等于目标就跳过（幂等）
            try:
                cur = (await self.page.locator(open_sel).first.inner_text()).strip()
            except Exception:
                cur = ""
            if cur and cur == str(val).strip():
                continue
            async with _input_guard():
                await self._human_click(self.page.locator(open_sel).first)
                await _settle(self.page, 500)
                item = self.page.locator(item_sel).first
                if await item.count() == 0:
                    raise SelectorError(f"平台 {self.p.key} 选型「{name}」未找到值「{val}」: {item_sel!r}")
                await self._human_click(item)
            await _settle(self.page, 500)

    async def _choose_upload_target(self, kind: str = "doc"):
        """选上传路径（通用）：返回 ("static", locator) 或 ("chooser", 上传框 locator)。

        kind: "doc"（文档口）/ "image"（图片口）。双入口平台（商汤）靠
        Provider.upload_image_box_index 区分下标（0=文档 1=图片）；静态 input
        平台（秘塔）只有一个口，两类同走静态路径，靠 accept 区分。
        """
        # 1) 静态 file input 优先（直接 set_input_files，最稳）。
        #    双 input 并存时按 kind 的 accept 选口，不能无脑取第一个。
        static_in = self.page.locator('input[type="file"]')
        if await static_in.count() > 0:
            return "static", await self._pick_static_input(static_in, kind)

        # 1.5) 菜单两段式（千问式）：点触发器→点对应项→input 挂载后按 accept 选口。
        if self.p.upload_menu_selector:
            item_sel = self.p.upload_menu_image if kind == "image" else self.p.upload_menu_doc
            if item_sel:
                await self._human_click(self.page.locator(self.p.upload_menu_selector).first)
                await _settle(self.page, 400)
                await self._human_click(self.page.locator(item_sel).first)
                await _settle(self.page, 400)
                fresh = self.page.locator('input[type="file"]')
                if await fresh.count() > 0:
                    return "static", await self._pick_static_input(fresh, kind)

        # 2) 无静态 file input → file chooser 模式
        sel = self.p.upload_box_selector or ""
        if not sel:
            raise UploadError(f"平台 {self.p.key} 无静态 file input 且未配 upload_box_selector，无法上传")
        box = self.page.locator(sel)
        n = await box.count()
        if n == 0:
            raise UploadError(f"平台 {self.p.key} 上传框未出现: {sel!r}")
        if kind == "image":
            idx = self.p.upload_image_box_index
            if idx is None:
                raise UploadError(f"平台 {self.p.key} 未声明图片入口下标（upload_image_box_index），无法选图片口")
            if idx >= n:
                raise UploadError(f"平台 {self.p.key} 图片口下标 {idx} 超出上传框数量 {n}（页面改版？）")
            return "chooser", box.nth(idx)
        return "chooser", box.first

    async def _pick_static_input(self, loc, kind: str):
        """在静态 file inputs 里按 kind 的 accept 后缀归属选口（双口并存时）。

        doc 优先含 .txt/.pdf/.docx 者，image 优先纯图片后缀者；判不出取第一个
        （单口平台语义不变）。只看 accept 字符串，不点不猜。
        """
        n = await loc.count()
        if n <= 1:
            return loc.first
        accepts = []
        for i in range(n):
            try:
                accepts.append((await loc.nth(i).get_attribute("accept")) or "")
            except Exception:
                accepts.append("")
        img_only = [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"]
        doc_mark = [".pdf", ".docx", ".txt", ".md"]
        for i, acc in enumerate(accepts):
            a = acc.lower()
            if kind == "image" and any(s in a for s in img_only) and not any(s in a for s in doc_mark):
                return loc.nth(i)
            if kind == "doc" and any(s in a for s in doc_mark):
                return loc.nth(i)
        return loc.first

    # ================== 会话时序（铁律：先选会话，再传附件） ==================
    # 商汤是单页应用：URL 恒为根路径，选中会话只活在前端状态里。
    # resume()/new_chat() 之后当前会话标题就是唯一坐标；任何刷新、
    # 导航、switch 都不许发生在附件上传与发送之间。
    # 上传状态机方法只做“等完成”，不做会话切换。会话守卫由子类提供。

    async def _expected_session_title(self) -> str:
        """当前目标会话标识。基类无标题会话概念（URL 定位），返回空＝不守卫。
        商汤子类覆写：resume 成功时把 cid 记入 self._expected_cid。"""
        return ""

    async def _assert_session_unchanged(self, stage: str) -> None:
        """守卫：expected 非空时，当前会话必须仍是它，否则明确报错、不继续。"""
        expected = getattr(self, "_expected_cid", "") or ""
        if not expected:
            return
        cur = await self._current_title()
        if cur != expected:
            raise SessionLostError(
                f"会话在「{stage}」丢失/串话：期望「{expected[:40]}」"
                f"当前「{cur[:40]}」。绝不在错会话上传或发送，请重新续接。"
            )

    async def _current_title(self) -> str:
        """当前会话标题。基类无此概念；商汤子类读首条 user 消息。"""
        return ""

    # ---- 附件状态机（统一事件驱动，见 docs/event-driven-wait.md）----
    _UPLOAD_CHIP_SEL = UPLOAD_CHIP  # 唯一定义在 core.selectors_sensetime
    _UPLOAD_BUSY_MARKERS = (
        "上传文档中",
        "上传中",
        "内容复杂，努力解析中",
        "努力解析中",
        "解析中",
        "理解文档中",
        "正在解析",
        "处理中",
    )

    async def _input_area_chip_texts(self) -> list[str]:
        """输入区待发附件卡片文本（排除已发送消息里的历史附件卡）。

        待发卡与历史卡外观相同，区别只在 DOM 位置：待发卡在输入框祖先子树里
        （QuestionInput_v2_fileContainer），历史卡在消息区 PopUser_file-wrap。
        以输入框为锚点向上找共同祖先，只取该子树。找不到输入框时退回全页，
        但生产路径（send 前后）输入框必然存在。
        """
        return (
            await self.page.evaluate(
                r"""(sel) => {
              const cards = [...document.querySelectorAll(sel)].filter(e => e.offsetParent);
              if (!cards.length) return [];
              const boxes = [...document.querySelectorAll('textarea, [contenteditable="true"]')]
                .filter(e => e.offsetParent);
              // 主框 placeholder=“请输入你想商量的问题”；次框（空 placeholder）是隐藏镜像。
              const box = boxes.find(e => (e.placeholder || '').includes('请输入')) || boxes[0];
              if (!box) return cards.map(e => (e.innerText || '').trim().replace(/\s+/g, ' '));
              const inInputArea = (card) => {
                let el = box;
                for (let d = 0; d < 8 && el; d++) {
                  if (el.contains(card)) return true;
                  el = el.parentElement;
                }
                return false;
              };
              return cards.filter(inInputArea)
                          .map(e => (e.innerText || '').trim().replace(/\s+/g, ' '));
            }""",
                self._UPLOAD_CHIP_SEL,
            )
            or []
        )

    async def _clear_pending_uploads(self) -> None:
        """上传前点掉输入区待发卡（绝不 reload）。

        实测：待发卡带 FileDisplay_close 关闭 svg，点击后卡片消失且
        不影响当前会话；reload 在单页应用里会丢选中会话（错序），禁用。
        只点输入区卡；清完仍有残留 → 明确报错，不带旧附件继续。
        """
        clicked = (
            await self.page.evaluate(
                """([sel, closeSel]) => {
              const boxes = [...document.querySelectorAll('textarea, [contenteditable="true"]')]
                .filter(e => e.offsetParent);
              const box = boxes.find(e => (e.placeholder || '').includes('请输入')) || boxes[0];
              if (!box) return 0;
              const inInputArea = (card) => {
                let el = box;
                for (let d = 0; d < 8 && el; d++) {
                  if (el.contains(card)) return true;
                  el = el.parentElement;
                }
                return false;
              };
              let n = 0;
              for (const card of [...document.querySelectorAll(sel)].filter(e => e.offsetParent && inInputArea(e))) {
                const close = card.querySelector(closeSel);
                if (close) {
                  close.dispatchEvent(new MouseEvent('click', {bubbles: true}));
                  n++;
                }
              }
              return n;
            }""",
                [self._UPLOAD_CHIP_SEL, UPLOAD_CLOSE],
            )
            or 0
        )
        if clicked:
            await _settle(self.page, 600)
            left = await self._input_area_chip_texts()
            if left:
                raise UploadError(
                    f"平台 {self.p.key} 上传前未能清干净输入区旧附件（点关闭后仍剩 {left!r}），拒绝继续上传"
                )

    async def _drop_files(self, files: list[tuple[str, bytes, str]]) -> None:
        """拖拽上传（全平台主路径，2026-12-16 定死）：合成 DataTransfer 直接 drop。

        弹窗路径（file chooser/set_input_files）不再主动用——拖拽失败明确抛
        UploadError，不静默回退弹窗。每家落点都是输入容器；芯片出现即由
        _wait_upload_ready 按完成态契约判定（进行时禁发、超时抛错）。
        files: [(name, buffer, mime)]，内容走 base64 进页面造 File 避转义。
        """
        import base64 as _b64

        payload = [
            {"name": n, "mime": m, "b64": _b64.b64encode(buf).decode("ascii")} for n, buf, m in files
        ]
        r = await self.page.evaluate(
            """async (items) => {
              const ce = document.querySelector('[contenteditable="true"], textarea');
              if (!ce) return 'no-input';
              // 落点：最近 form > 含 pending-files 的容器（mock）> rounded 祖先 > 上溯三层。
              // 千问实测落 rounded 容器；mock 的 #composer 监听不在 rounded 祖先上，须冒泡命中。
              const box = ce.closest('form')
                || document.getElementById('composer')
                || ce.closest('div[class*="rounded"]')
                || ce.parentElement.parentElement.parentElement;
              if (!box) return 'no-dropzone';
              const dt = new DataTransfer();
              for (const it of items) {
                const bin = atob(it.b64);
                const bytes = new Uint8Array(bin.length);
                for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                dt.items.add(new File([bytes], it.name, {type: it.mime}));
              }
              const opts = {bubbles: true, cancelable: true, dataTransfer: dt};
              box.dispatchEvent(new DragEvent('dragenter', opts));
              box.dispatchEvent(new DragEvent('dragover', opts));
              box.dispatchEvent(new DragEvent('drop', opts));
              return 'dropped:' + items.map(i => i.name).join(',');
            }""",
            payload,
        )
        if not str(r).startswith("dropped:"):
            raise UploadError(f"平台 {self.p.key} 拖拽未落地: {r!r}（无输入容器/无落点）")

    async def _wait_upload_ready(self, names: str | list[str], pre_existing: set[str], timeout: float = 60.0) -> None:
        """等新卡片进入完成态。进行时文案在 → 继续等；超时 → UploadError。

        无卡片平台（静态 input）：set_files 成功即就绪，直接返回——但先确认
        页面确实没有卡片节点，避免刚上传未渲染就误放行（有卡片平台不走此路）。
        names 可单文件或多文件列表：每个文件都必须出现新卡且全部卡都完成态才放行。
        """
        if isinstance(names, str):
            names = [names]
        stems = [n.rsplit(".", 1)[0] if "." in n else n for n in names]
        has_any = await self.page.evaluate("(sel) => !!document.querySelector(sel)", self._UPLOAD_CHIP_SEL)
        if not has_any:
            return  # 无卡片 UI 平台：浏览器已收文件即就绪
        deadline = time.monotonic() + timeout
        last_fresh: list[str] = []
        while time.monotonic() < deadline:
            fresh = [t for t in await self._input_area_chip_texts() if t not in pre_existing]
            last_fresh = fresh
            busy = any(m in t for t in fresh for m in self._UPLOAD_BUSY_MARKERS)
            # 文档卡带文件名，按 stem 命中判定；每个文件都出现新卡且全部脱离进行时才放行
            named = all(any(stem in t for t in fresh) for stem in stems)
            if named and not busy:
                return
            # 图片卡（千问 fileListRow：缩略图+提示文案文本非空；商汤 FileDisplay_imageContainer：空文本）：
            # 按新卡计数对齐 + 无进行时标记判定（图片无解析链，新卡齐即完成）。
            # 不强制文本空——千问图片卡带固定提示文案（帮我分析一下图片内容）。
            if len(fresh) >= len(names) and not busy:
                return
            await _settle(self.page, 500)
        fresh_html = ""
        try:
            fresh_html = str(
                await self.page.evaluate(
                    "(sel) => { const c=[...document.querySelectorAll(sel)].filter(e=>e.offsetParent); "
                    "return c.length ? c[c.length-1].outerHTML.slice(0,1200) : '(无卡)'; }",
                    self._UPLOAD_CHIP_SEL,
                )
                or ""
            )
        except Exception:
            fresh_html = "(取 HTML 失败)"
        raise UploadError(
            f"平台 {self.p.key} 文件 {names!r} 未进入可发送状态"
            f"（等待超时：新附件卡未出现、未齐或仍在上传/解析中，旧附件不算；"
            f"最后新卡文本：{last_fresh!r}；卡 HTML：{fresh_html}）"
        )

    async def _attach_file(self, *, name: str | list[str], set_files) -> None:
        """附件时序唯一入口：守卫会话 → 清待发 → 快照 → 设文件 → 等完成 → 守卫会话。

        调用方（upload_file/upload_payload）只负责构造 set_files 回调，
        选会话/resume 已在此之前由 ask 主流程完成（先选，再传）。本方法
        绝不 reload、绝不导航、绝不切会话。
        """
        await self._assert_session_unchanged("上传前")
        await self._clear_pending_uploads()
        await self._assert_session_unchanged("清附件后")
        pre_existing = set(await self._input_area_chip_texts())
        await set_files()
        await self._wait_upload_ready(name, pre_existing)
        await self._assert_session_unchanged("附件就绪后")

    async def upload_file(self, path: str) -> None:
        """上传本地文件（通用实现，见 docs/file-upload.md）。失败明确抛错。"""
        import pathlib

        f = pathlib.Path(path).expanduser()
        if not f.is_file():
            raise UploadError(f"文件不存在: {path!r}")
        abs_path = str(f.resolve())

        data = f.read_bytes()

        async def _set() -> None:
            # 主路径：拖拽（全平台统一，弹窗不再主动用）
            await self._drop_files([(pathlib.Path(abs_path).name, data, "application/octet-stream")])

        await self._attach_file(name=pathlib.Path(abs_path).name, set_files=_set)

    async def upload_images(self, payloads: list[dict]) -> None:
        """图片直传（原名、不改名）：走平台图片口（静态 input 或图片下标入口）。

        payloads: [{name, mimeType, buffer}, ...]，名字后缀已在 MCP 阶段按平台
        性质校验（upload_policy）。与文档直传共用同一 set_files 机制，只是选口不同。
        """
        if not payloads:
            raise UploadError(f"平台 {self.p.key} 图片列表为空")

        async def _set() -> None:
            await self._drop_files(
                [(p["name"], p.get("buffer", b""), p.get("mimeType", "application/octet-stream")) for p in payloads]
            )

        await self._attach_file(name=[p["name"] for p in payloads], set_files=_set)

    async def upload_payloads(self, payloads: list[dict]) -> None:
        """多文件内存直传（不落盘）：每个文件独立 FilePayload，平台原生多文件接收。

        payloads: [{name, mimeType, buffer}, ...]。名字须已是平台白名单后缀
        （bundler.upload_name 改名：原名追加 .txt）。进行时卡全成才放行发送。
        """
        if not payloads:
            raise UploadError(f"平台 {self.p.key} 多文件上传列表为空")

        async def _set() -> None:
            await self._drop_files(
                [(p["name"], p.get("buffer", b""), p.get("mimeType", "application/octet-stream")) for p in payloads]
            )

        await self._attach_file(name=[p["name"] for p in payloads], set_files=_set)

    async def upload_payload(self, name: str, buffer: bytes, mime: str = "text/plain") -> None:
        """内存上传（不落盘）：拖拽直传，见 docs/bundler.md。"""

        async def _set() -> None:
            await self._drop_files([(name, buffer, mime)])

        await self._attach_file(name=name, set_files=_set)

    async def send(self, text: str) -> None:
        box = await self.pick_input()
        if box is None:
            raise RuntimeError("未找到聊天输入框（请确认已登录/页面已就绪）")
        try:
            await box.wait_for(state="visible", timeout=15000)
            await _wait_until(lambda: box.is_enabled(), timeout=10.0, stage="等输入框可用")
        except Exception:
            pass
        # 整个输入序列（点击输入框/打字/按发送）都是浏览器级输入 → 全局串行。
        # 可重入锁：_human_click 内部还会再进锁（不嵌套死锁）。
        async with _input_guard():
            await self._send_locked(text, box)

    async def _human_type(self, box, text: str) -> None:
        """拟人打字：逐字键盘事件 + 自然抖动间隔（不匀速）。

        节奏契约（防风控匀速特征）：
        - 每字间隔在设置区间 [min,max] 均匀随机，不是固定 delay；
        - 约 8% 的键后长停顿（思考），标点后额外多停；
        - 偶发连打（间隔取区间下限附近）。
        逐字走 press_sequentially 的单字事件序列，禁止 fill 冒充短文手打。
        """
        _, lo_ms, hi_ms = get_typing()
        for ch in text:
            await box.press_sequentially(ch, delay=random.randint(lo_ms, hi_ms))
            r = random.random()
            if r < 0.08:
                await asyncio.sleep(random.uniform(0.25, 0.7))  # 偶发长停顿（思考/回看）
            elif ch in '，。！？、；：,.!?;:' and random.random() < 0.5:
                await asyncio.sleep(random.uniform(0.12, 0.35))  # 标点后多停
            elif r < 0.25:
                await asyncio.sleep(random.uniform(0.0, 0.03))  # 偶发连打

    async def _send_locked(self, text: str, box) -> None:
        if self.p.fast_mode:
            # 后台 tab 输入事件会被挂起 → 仍需 bring_to_front（窗口已在屏幕外，无感）
            await self.page.bring_to_front()
            await box.click()
            await box.fill(text)
            if self.p.send_selector:
                await self.page.locator(self.p.send_selector).first.click()
            else:
                await self.page.keyboard.press("Enter")
            return
        await self._dismiss_overlays(box)
        await self._human_click(box)
        max_len, _, _ = get_typing()
        if len(text) <= max_len:
            await self._human_type(box, text)
        else:
            await box.fill(text)
        if self.p.send_selector:
            btn = self.page.locator(self.p.send_selector).first
            await self._human_click(btn)
        else:
            await self.page.keyboard.press("Enter")

    async def resume(self, cid: str) -> None:
        url = self.p.conversation_url_fmt.format(base=self.p.url.rstrip("/"), id=cid)
        await self.goto_session(url)

    async def goto_session(self, url: str) -> None:
        ready = selector_candidates(self.p.ready_selector)
        try:
            await self.page.goto(url, wait_until="domcontentloaded")
        except Exception:
            # 慢 SPA（如千问）domcontentloaded 迟迟不到会先抛超时——导航本身已
            # commit（URL 已变），改为事件驱动等 ready 选择器到达即算就绪。
            # 只有 ready 也到不了才让原本的失败路径继续（session_alive 会判失效）。
            if ready:
                try:
                    await self.page.wait_for_selector(
                        " | ".join(f"{s} >> visible=true" for s in ready), state="visible", timeout=20000
                    )
                except Exception:
                    pass
            else:
                raise
        if ready:
            try:
                await self.page.wait_for_selector(
                    " | ".join(f"{s} >> visible=true" for s in ready), state="visible", timeout=20000
                )
            except Exception:
                pass
        # 删掉旧的固定 wait_for_timeout(3000)：ready_selector 已事件驱动等过页面就绪，
        # 这 3 秒是猜时间冗余（ready 出现就浪费，没出现也救不了）。

    async def current_cid(self) -> str:
        async def _url_has_id() -> bool:
            return bool(re.search(self.p.conversation_id_pattern, self.page.url))

        try:
            # 慢 SPA（千问约 16s 才渲染完、URL 跳转晚）：等 id 的窗口必须覆盖渲染周期，
            # 否则首问后读到空 cid 会绑空、下一轮必然新开（续接事故根因）。
            await _wait_until(_url_has_id, timeout=30.0, stage="等会话 URL 出现 id")
        except TimeoutError:
            return ""  # URL 模式无 id（子类自理）：按契约返回空，不臆造
        m = re.search(self.p.conversation_id_pattern, self.page.url)
        return m.group(1) if m else ""

    async def session_alive(self) -> bool:
        """已导航到某会话后，判断该会话是否还活着（消息区有历史内容）。

        用于「token 绑定的会话被用户删了」检测：goto_session 不会报错/重定向
        （平台对失效会话静默降级），唯一可靠信号是**消息区是否渲染出历史消息**。
        被删会话 → 消息区空 → False。
        """
        if not self.p.message_list_selector:
            return True  # 没配消息区选择器 → 无从判断，不拦（保持旧行为）

        # 消息区渲染是异步的（并发/跨平台时更慢），**不能立即判空**——
        # 立即查会偶发误判「会话失效」（实际只是渲染没完）。事件驱动等多渲染。
        async def _rendered() -> bool:
            els = self.page.locator(self.p.message_list_selector)
            n = await els.count()
            for i in range(n):
                txt = await els.nth(i).inner_text()
                if txt and txt.strip():
                    return True
            return False

        try:
            # 慢 SPA（千问约 16s 才渲染到 complete）：4s 太短必误判会话失效。
            # 拉到与页面加载语义一致的上限，消息区一非空立即返回（事件驱动）。
            await _wait_until(_rendered, timeout=30.0, stage="等会话消息区渲染")
            return True
        except TimeoutError:
            return False  # 等多久了仍空 → 真失效

    # -- 完成判定 ------------------------------------------------------

    async def _generating(self) -> bool:
        """生成中：存在**可见**的生成元素。

        不能只看 `.first`：页面里常有常驻隐藏的 loading 元素排在前面，
        真生成中的那个在后面。必须“任一匹配元素可见”才算。
        """
        if not self.p.generating_selector:
            return False
        try:
            locs = self.page.locator(self.p.generating_selector)
            for i in range(await locs.count()):
                try:
                    if await locs.nth(i).is_visible():
                        return True
                except Exception:
                    continue
            return False
        except Exception:
            return False

    async def _messages_text(self) -> str:
        """取消息区文本；exclude_selectors 里的噪声元素先剔除。

        所有平台都配了 message_list_selector，抓不到 = 配置过期/改版 → 抛错。
        """
        if not self.p.message_list_selector:
            return ""
        els = self.page.locator(self.p.message_list_selector)
        n = await els.count()
        if n == 0:
            raise SelectorError(
                f"消息区选择器配了却没命中: {self.p.message_list_selector!r}（平台 {self.p.key}，可能改版了）"
            )
        start = n - 1 if self.p.last_message_only else 0
        excludes = list(self.p.exclude_selectors or [])
        txt = ""
        for i in range(start, n):
            part = await els.nth(i).evaluate(
                "(el, ex) => { const c = el.cloneNode(true); "
                "ex.forEach(s => c.querySelectorAll(s).forEach(n => n.remove())); "
                "return c.innerText; }",
                excludes,
            )
            txt += (part or "") + "\n"
        return self._normalize(txt)

    def _normalize(self, text: str) -> str:
        if self.p.anchor_normalize:
            text = re.sub(r"\s+", " ", text).strip()
        text = re.sub(r"[（(]\s*[)）]", "", text)
        return text

    # -- 思考区 / 引用来源（对齐 OpenAI reasoning + 检索注入）-----------

    async def _answer_text(self) -> str:
        """配了 answer_selector 时直接取结果区（思考区/toggle/工具栏都不混进来）。

        不配则回退到「从消息区切 prompt」的老逻辑。
        """
        sel = self.p.answer_selector
        if not sel:
            return ""
        loc = self.page.locator(sel)
        # 流式回答：消息区(content_msg-container)先出文本、markdown 容器(MarkdownTextV2)
        # 稍后挂上。这里短暂重试等它出现（最多 ~3s），避免判定完成后立即读 → SELECTOR_MISS。
        try:
            await loc.first.wait_for(state="attached", timeout=3000)
        except Exception:
            pass
        if await loc.count() == 0:
            raise SelectorError(f"结果区选择器配了却没命中: {sel!r}（平台 {self.p.key}）")
        # 取最后一个**可见**节点：智谱每轮两个 markdown-body（隐藏思考块 + 正式回答），
        # 直接 loc.last 可能拿到隐藏思考块或上一轮答案（实测串轮）。
        n = await loc.count()
        for i in range(n - 1, -1, -1):
            el = loc.nth(i)
            try:
                if await el.is_visible():
                    return self._normalize(await el.inner_text())
            except Exception:
                continue
        return self._normalize(await loc.last.inner_text())

    def _extract_answer(self, text: str, prompt: str) -> str:
        norm_prompt = self._normalize(prompt)
        idx = text.find(norm_prompt)
        ans = text[idx + len(norm_prompt) :] if idx >= 0 else text
        ans = ans.strip()
        if len(ans) > self.p.answer_max_len:
            ans = ans[: self.p.answer_max_len]
        return ans or text

    async def wait_answer(self, prompt: str, timeout: float = 90.0) -> str:
        """等回答完成：浏览器内 MutationObserver + Promise，Python 零轮询。

        长上下文友好：只在 DOM 真变化时重算（debounce），不在 Python 侧
        每 50ms 把整段回答 clone+normalize 一遍。

        不用 wait_for_function：它在 goto_session 导航后 context 变化时
        即使 tick 已 done 也不 resolve（实测）。这里在 goto 之后才装 observer，
        且用 evaluate 返回的 Promise（Playwright 自动 await）。
        失败就抛错，不藏。
        """
        time.monotonic() + timeout
        gen_sel = self.p.generating_selector or ""
        need_stable = STABLE_ROUNDS if gen_sel else (self.p.fallback_stable_rounds or FALLBACK_STABLE)
        exclude = self.p.exclude_selectors or ()
        captcha_css = ",".join(s for s in CAPTCHA_SELECTORS if not s.startswith("text="))
        captcha_texts = [s[5:] for s in CAPTCHA_SELECTORS if s.startswith("text=")]
        cfg = [
            self.p.message_list_selector,
            gen_sel,
            need_stable,
            exclude[0] if exclude else "",
            prompt,
            captcha_css,
            captcha_texts,
            self._normalize(prompt),
            # 发送确认用户区：配置优先（user_message_selector），子类常量兜底（商汤）
            self.p.user_message_selector or getattr(self, "_OBSERVER_USER_SEL", ""),
            # 回答卡选择器（千问 qk 卡片式）：observer 按卡计数判稳，防旧卡冒充本轮
            self.p.answer_selector or "",
            # 完成文本信号（如 Kimi 思考已完成）：出现即判本轮答完
            self.p.done_text or "",
        ]

        # 装 observer 的 Promise：DOM 变化 → debounce → tick → done/captcha 时 resolve
        await self.page.evaluate(_OBSERVER_INIT_JS, cfg)
        state = await self.page.evaluate(_WAIT_PROMISE_JS, [timeout * 1000, _OBSERVER_TICK_JS, need_stable])

        if state == "captcha":
            if self.headless:
                raise CaptchaError("检测到安全验证（headless 模式无法人工通过）")
            sysapi.handle_captcha(self.p.key)
            # 等人工处理：再挂一次 Promise（验证码消失后继续等回答）
            state = await self.page.evaluate(_WAIT_PROMISE_JS, [CAPTCHA_WAIT * 1000, _OBSERVER_TICK_JS, need_stable])
            if state == "captcha":
                raise CaptchaError("验证码人工处理超时")
        if state != "done":
            raise TimeoutError("等待回答超时")
        txt = await self._messages_text()
        if not txt:
            raise TimeoutError("等待回答超时（回答区为空）")
        direct = await self._answer_text()
        return (direct or self._extract_answer(txt, prompt))[: self.p.answer_max_len]

    async def wait_login_state(self, timeout: float = 10.0) -> None:
        """事件驱动等登录态渲染：轮询到 logged_in/logged_out 任一选择器出现。

        取代旧的固定 wait_for_timeout(2000)——那是猜渲染时间，网慢误判、网快浪费。
        至少一个登录态选择器出现 = 页面就绪，与网速无关。有界（timeout）。
        """
        in_sels = selector_candidates(self.p.logged_in_selector)
        out_sels = selector_candidates(self.p.logged_out_selector)
        if not in_sels and not out_sels:
            return  # 没配登录态选择器，无从等，交由 check_logged_in 报错

        async def _state_shown() -> bool:
            return bool(
                (in_sels and await self._first_present(in_sels) is not None)
                or (out_sels and await self._first_present(out_sels) is not None)
            )

        try:
            await _wait_until(_state_shown, timeout=timeout, stage="等登录态渲染")
        except TimeoutError:
            pass  # 超时不抛：交由 check_logged_in 按最终状态明确判定/报错

    async def check_logged_in(self) -> bool:
        """用平台配置判断登录态。

        只看可见性：常驻隐藏元素不算。两个都没配 → 无法判断，抛 SelectorError。
        明确检查，不吞异常（吞了就会把「掉登录」藏成后面的超时）。
        login_free=true（免登录站，如 Jimmy）→ 直接判已登录，不查选择器。
        """
        if getattr(self.p, "login_free", False):
            return True
        in_sels = selector_candidates(self.p.logged_in_selector)
        if in_sels:
            loc = await self._first_present(in_sels)
            return loc is not None
        out_sels = selector_candidates(self.p.logged_out_selector)
        if out_sels:
            loc = await self._first_present(out_sels)
            return loc is None
        raise SelectorError(f"平台 {self.p.key} 没配任何登录态选择器，无法判断是否掉登录")


class SenseTimeDriver(AsyncWebDriver):
    """商汤专属驱动：会话续接走**侧边栏标题**，不走 URL。

    商汤 URL 恒为 https://chat.sensetime.com/（无会话 id），conversation_url_fmt
    无效（resume(goto) 会导航到假 URL）。真实会话标识在**侧边栏项标题**里
    （= 该会话首条用户提问文本），且侧边栏是虚拟滚动（DOM count 含占位元素）。

    为不破坏标准契约（resume(cid) / current_cid() / pool.bind(...,cid,url)），
    这里把「cid」就当作「侧边栏标题」用：
      - current_cid()   → 当前活动会话的标题（可见项去重后，取最新/活动项）
      - resume(title)   → 点侧边栏标题匹配的项（不导航 URL）
    主循环、MCP 工具、sessions 池全部无感。
    """

    session_by_url = False  # 商汤 URL 无会话 id；会话标识 = 侧边栏标题（见本类文档）

    _USER_MSG = USER_QUESTION  # 商汤 user 消息（= 会话标题来源），唯一定义在 selectors_sensetime
    _OBSERVER_USER_SEL = USER_QUESTION  # observer 发送确认用（见基类 cfg 第 9 项）

    # 选择器唯一定义在 core.sensetime_sidebar；此处只作类级别名供本类引用
    _HIST = _SIDEBAR_HIST_ITEM
    _STOP = STOP_INDICATOR  # 唯一定义在 core.selectors_sensetime

    async def _ensure_side_open(self) -> None:
        """委托 core.sensetime_sidebar.ensure_side_open（全仓唯一实现）。"""
        await _sidebar_ensure_open(self.page)

    async def _visible_titles(self) -> list[str]:
        """委托 sidebar.visible_titles（展开 + 可见/非空/去重）。"""
        return await _sidebar_visible_titles(self.page)

    async def _click_title(self, title: str) -> bool:
        """点侧边栏标题匹配的项；等生成信号消失（事件驱动）。

        匹配规则：**侧边栏标题是完整 prompt 的前缀截断**（商汤把长标题裁成 ~21 字），
        所以用 `title.startswith(txt)` 而非精确 `==`——完整 prompt 以侧边栏截断标题开头即命中。
        侧边栏是虚拟滚动：目标标题可能因刷新/滚动未渲染出来，需等它出现（事件驱动）。
        """
        await self._ensure_side_open()
        for _ in range(8):
            titles = await self._visible_titles()
            # 前缀匹配：侧边栏标题（截断）是完整 prompt 的开头
            if any(title.startswith(t) or t in title for t in titles if t):
                break
            await asyncio.sleep(POLL_DELAY * 2)  # 侧边栏懒加载轮询（POLL_DELAY 的 2 倍）
        items = self.page.locator(self._HIST)
        n = await items.count()
        for i in range(n):
            try:
                el = items.nth(i)
                if not await el.is_visible():
                    continue
                txt = (await el.inner_text()).strip()
            except Exception:
                continue
            # 前缀匹配（侧边栏截断标题 → 完整 prompt 以它开头）
            if txt and (title.startswith(txt) or txt in title):
                await self._human_click(el)
                try:
                    await self.page.wait_for_selector(self._STOP, state="hidden", timeout=30000)
                except Exception:
                    pass
                return True
        return False

    _expected_cid: str = ""

    async def resume(self, cid: str) -> None:
        """先选会话（时序铁律第 1 步）：点侧边栏选中目标会话并确认标题一致。

        点完等历史渲染，再复核 _current_title()==cid；任一不对明确报错。
        成功后把 cid 记入 _expected_cid，后续上传/发送全程守卫比对。
        本方法绝不 reload/导航（商汤 URL 无会话 id，导航即丢会话）。
        """
        cur = ""
        try:
            cur = await self._current_title()
        except Exception:
            cur = ""
        if cid and cur == cid:
            # 已停在目标会话（hub 常驻页）：不点侧边栏（懒加载+off-screen 会超时）
            self._expected_cid = cid
            return
        if not cid or not await self._click_title(cid):
            raise SessionLostError(f"商汤侧边栏找不到会话「{cid[:30]}」——可能被删了/被滚出视野，请重新握手。")
        await self._wait_history_rendered()
        cur2 = await self._current_title()
        # _click_title 用前缀匹配，标题可能被截断；第一条用户消息应与 cid 一致或以其为前缀
        if cur2 != cid and not (cur2.startswith(cid) or cid.startswith(cur2)):
            raise SessionLostError(f"选会话后标题不一致：期望「{cid[:40]}」当前「{cur2[:40]}」，拒绝继续。")
        self._expected_cid = cur2 or cid

    async def _expected_session_title(self) -> str:
        return getattr(self, "_expected_cid", "") or ""

    async def _assert_session_unchanged(self, stage: str) -> None:
        """商汤守卫实现：expected 非空时当前标题必须仍一致（截断前缀兼容）。"""
        expected = getattr(self, "_expected_cid", "") or ""
        if not expected:
            return
        cur = await self._current_title()
        if cur == expected or cur.startswith(expected) or expected.startswith(cur):
            return
        raise SessionLostError(
            f"会话在「{stage}」丢失/串话：期望「{expected[:40]}」"
            f"当前「{cur[:40]}」。绝不在错会话上传或发送，请重新续接。"
        )

    async def _current_title(self) -> str:
        """当前会话标题 = 消息区首条 user 消息（商汤会话标题 = 首条提问）。

        读的是**当前已渲染的消息区**（同步渲染，不依赖侧边栏懒加载），
        所以窗口 off-screen 也能拿到。
        """
        els = self.page.locator(self._USER_MSG)
        n = await els.count()
        if n == 0:
            return ""
        return (await els.first.inner_text()).strip()

    async def _wait_history_rendered(self) -> None:
        """等会话切换后消息区渲染出内容（事件驱动，不猜时间）。"""
        sel = self.p.message_list_selector
        if not sel:
            return
        els = self.page.locator(sel)
        for _ in range(10):  # 最多 ~10s
            n = await els.count()
            if n > 0:
                for i in range(min(n, 10)):
                    try:
                        txt = await els.nth(i).inner_text()
                        if txt and txt.strip():
                            return
                    except Exception:
                        continue
            await asyncio.sleep(POLL_DELAY * 2)  # 侧边栏懒加载轮询（POLL_DELAY 的 2 倍）

    #: 首条提问文本 = 商汤会话标题（平台行为：侧边栏标题 = 首条用户提问）。
    #: 不靠侧边栏读标题（要等 ~6s 加载），直接用提问文本当会话标识。
    _first_prompt: str = ""

    async def set_model(self, model: str | None) -> None:
        """商汤模型切换：**两步**（点开下拉 → 选模型项），不是 tab 单步。

        商汤模型在顶部下拉（SenseNova-V6.5-Pro），通用 set_model 只点一次
        定位不到（下拉没开）。这里先点开 models.selector，再点 item_selector 项。
        """
        if not model:
            return
        mcfg = self.p.models or {}
        if not mcfg:
            return
        # 已是目标模型就跳过：点开下拉会干扰当前会话（商汤切换模型会重置会话视图）
        cur = self.page.locator(MODEL_TEXT).first
        if await cur.count() > 0 and model in (await cur.inner_text()):
            return
        # ① 点开下拉
        drop_sel = mcfg.get("selector", "")
        drop = self.page.locator(drop_sel).first
        if await drop.count() == 0:
            raise SelectorError(f"平台 {self.p.key} 模型下拉未出现: {drop_sel!r}")
        # 点开 → 选模型项，连续点击不能被别的平台的点击插断（坐标覆盖）
        async with _input_guard():
            await self._human_click(drop)
            await _settle(self.page, 400)
            # ② 点模型项（文本匹配，含 "SenseNova-V6.5-Pro"）
            item_sel = mcfg.get("item_selector", "")
            if not item_sel:
                raise SelectorError(f"平台 {self.p.key} 没配模型项选择器 item_selector")
            item = self.page.locator(f"{item_sel}:has-text('{model}')").first
            if await item.count() == 0:
                raise SelectorError(f"平台 {self.p.key} 未找到模型项「{model}」: {item_sel!r}")
            await self._human_click(item)
            await _settle(self.page, 600)

    async def set_options(self, options: dict | None) -> None:
        """商汤选项开关（深度思考/联网）：**状态感知 + 点到位验证**（不盲点）。

        开关的 DOM 特征：选中态 class 带 `Chat_v2_selected__c5f3w`（实测）。
        每个维度先读当前选中态，与目标比对，需要才点；点完复查选中态，
        没切到就再点（最多 3 次）——不静默假设点中。
        """
        if not options:
            return
        opt_cfg = self.p.options or {}
        for name, val in options.items():
            cfg = opt_cfg.get(name) or {}
            if (cfg.get("type") or "toggle") != "toggle":
                continue  # single 维度不归商汤驱动处理
            target_on = str(val) == "开"
            sel = cfg.get("selector") or ""
            if not sel:
                continue  # 无 selector（未维护）→ 跳过
            loc = self.page.locator(sel).first
            if await loc.count() == 0:
                # 目标「关」+ 页面没渲染该开关 → 无动作（已关/无此控制）
                # 目标「开」+ 没找到 → 明确报错（不静默）
                if not target_on:
                    continue
                raise SelectorError(f"平台 {self.p.key} 选项「{name}」开关未出现: {sel!r}")

            async def _is_selected(sel: str = sel) -> str:
                # 返回 'on'/'off'：读按钮 class 是否带 selected。
                # sel 可能含 Playwright 伪类（:has-text），原生 querySelector 不支持 → 用 locator。
                lc = self.page.locator(sel).first
                return (
                    "unknown"
                    if await lc.count() == 0
                    else await lc.evaluate("(b) => /selected/i.test(b.className||'') ? 'on' : 'off'")
                )

            for _ in range(3):
                cur = await _is_selected()
                if cur == "unknown":
                    continue
                if (cur == "on") == target_on:
                    break  # 已是目标态，不用点
                async with _input_guard():
                    await self._human_click(loc)
                await _settle(self.page, 400)
                # 商汤「联网」点击会弹出说明浮层，Esc 关闭（挡后续交互）。
                try:
                    await self.page.keyboard.press("Escape")
                    await _settle(self.page, 200)
                except Exception:
                    pass
            # 最终验证（不兜底：切不到位就抛错，明确报）
            final = await _is_selected()
            if final == "unknown":
                return  # 读不到状态（选择器没匹配上），不静默造假
            if (final == "on") != target_on:
                raise SelectorError(
                    f"平台 {self.p.key} 选项「{name}」切不到目标态「{val}」（当前={'开' if final == 'on' else '关'}）"
                )

    async def new_chat(self) -> None:
        await super().new_chat()
        self._first_prompt = ""
        self._expected_cid = ""  # 新会话无标题可比，守卫跳过；首问发送后由 current_cid 绑定
        await self._wait_new_chat_empty()

    async def _wait_new_chat_empty(self, timeout: float = 10.0) -> None:
        """等新会话消息区清空（商汤 new_chat 后旧消息异步移除）。"""
        sel = self.p.message_list_selector or MSG_CONTAINER
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            n = await self.page.locator(sel).count()
            # 消息区项数 <= 1（只剩占位/空）视为新会话
            if n <= 1:
                txt = await self.page.evaluate(
                    f"() => {{ const e=document.querySelector({json.dumps(sel)});"
                    " return e? (e.innerText||'').trim():''; }}"
                )
                if not txt:
                    return
            await asyncio.sleep(POLL_DELAY)

    async def send(self, prompt: str) -> None:
        # 只在新建会话首问时记 _first_prompt（current_cid 契约）；续接会话绝不覆盖。
        # 旧实现 `if not self._first_prompt` 会把续接轮的普通提问误记成会话标识。
        if not self._first_prompt and not await self._current_title():
            self._first_prompt = (prompt or "").strip()
        await super().send(prompt)

    async def current_cid(self) -> str:
        """会话标识 = 首条提问文本（= 侧边栏标题）。秒出，不等侧边栏加载。"""
        if self._first_prompt:
            return self._first_prompt
        # 未通过本驱动提问（如直接 resume 进来）→ 读侧边栏顶部标题
        titles = await self._visible_titles()
        return titles[0] if titles else ""

    async def goto_session(self, url: str) -> None:
        # 商汤不认 URL 会话定位；若主流程按 url 进来，退化为找最新会话
        titles = await self._visible_titles()
        if titles:
            await self._click_title(titles[0])
