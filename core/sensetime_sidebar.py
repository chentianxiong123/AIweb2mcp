"""商汤侧边栏的唯一页面操作层：选择器、展开、枚举、删除只准走这里。

规范（全仓唯一入口，禁止在驱动/归档/工具里复制）：
- 选择器常量（HistItem / Content / Icons）只在此定义；
- ensure_side_open(page)：统一展开逻辑（先查可见标题，已展开不重复点；
  折叠时按统一坐标候选点击并事件驱动等标题出现）；
- visible_titles(page)：枚举可见、非空、去重后的真实会话标题（虚拟滚动
  会重复渲染同一标题，必须去重），不做全量滚动抓取（那是归档的职责）；
- delete_by_title(page, kw)：删一条标题匹配的会话（JS dispatchEvent 点删除
  图标 svg[2]，再点确认框「确定」），返回明确状态字符串，不静默。

坐标规范：商汤窗口由 core/browser_spec.py 统一了窗口尺寸/viewport，
坐标点击才有意义。EXPAND_POINTS 是唯一候选表，新增/调整只改这里。

本模块只依赖 Playwright async 的 Page 结构（locator/evaluate/mouse），
不 import 任何业务模块 —— 驱动层、归档层、tools 三方共用，无循环依赖。
"""

from __future__ import annotations

import asyncio
from typing import Any

from core.waiting import POLL_DELAY, settle

HIST_ITEM = '[class*="chat-history-item"]'
HIST_CONTENT = '[class*="chat-history-item-content"]'
HIST_ICONS = '[class*="chat-history-item-icons"]'

# 展开按钮坐标候选（左上角箭头，无稳定选择器）：依次尝试，点击只点首个
# 能点的；后续以“可见标题出现”为准（事件驱动），不以点击成功为准。
EXPAND_POINTS: tuple[tuple[int, int], ...] = ((33, 89), (25, 74), (20, 74), (30, 68))

# 删除确认框按钮文案（中间空格是商汤排版，匹配时先去空格再比对）
_OK_TEXT = "确定"
_CANCEL_TEXT = "取消"


async def _has_visible_title(page: Any) -> bool:
    """侧边栏是否已有可见非空标题（历史列表加载完成的信号）。"""
    items = page.locator(HIST_ITEM)
    n = await items.count()
    for i in range(min(n, 20)):
        try:
            el = items.nth(i)
            if not await el.is_visible():
                continue
            if (await el.inner_text()).strip():
                return True
        except Exception:
            continue
    return False


async def ensure_side_open(page: Any) -> None:
    """确保侧边栏已展开且历史列表加载完成。

    已展开（可见标题已存在）直接返回，不重复点（重复点会把已展开的收起）。
    折叠时按 EXPAND_POINTS 顺序点左上角展开按钮，随后事件驱动轮询
    “可见标题出现”，最多重试 3 轮。
    """
    for _ in range(3):
        try:
            if await _has_visible_title(page):
                return
        except Exception:
            pass
        for cx, cy in EXPAND_POINTS:
            try:
                await page.mouse.click(cx, cy)
                break
            except Exception:
                continue
        for _ in range(12):
            try:
                if await _has_visible_title(page):
                    return
            except Exception:
                pass
            await asyncio.sleep(POLL_DELAY)


async def visible_titles(page: Any) -> list[str]:
    """侧边栏可见项标题：可见 + 非空 + 按文本去重（虚拟滚动占位除外）。"""
    await ensure_side_open(page)
    items = page.locator(HIST_ITEM)
    n = await items.count()
    out: list[str] = []
    seen: set[str] = set()
    for i in range(n):
        try:
            el = items.nth(i)
            if not await el.is_visible():
                continue
            txt = (await el.inner_text()).strip()
        except Exception:
            continue
        if not txt or txt in seen:
            continue
        seen.add(txt)
        out.append(txt)
    return out


async def delete_one(page: Any, kw: str) -> str:
    """删一条标题匹配（kw 为空=首条）的会话。

    返回明确状态：'deleted' / 'no-item' / 'no-del-icon' /
    'confirm=no-dialog' / 'confirm=no-ok-btn'。不静默假成功：
    确认框没点到就取消弹窗并如实回报。
    删除图标容器默认隐藏（hover 才显形），DOM 坐标点不到，故走 JS
    dispatchEvent（与历史已实测一致；ant-modal 会拦截真实点击坐标）。
    """
    r = await page.evaluate(
        """(kw) => {
      const items = [...document.querySelectorAll('[class*="chat-history-item"]')]
        .filter(e => e.offsetParent);
      const titleOf = e => {
        const c = e.querySelector('[class*="chat-history-item-content"]');
        return (c ? (c.innerText || '').trim() : (e.innerText || '').trim());
      };
      const it = kw ? items.find(e => titleOf(e).indexOf(kw) >= 0) : items[0];
      if (!it) return 'no-item';
      const icons = it.querySelector('[class*="chat-history-item-icons"]');
      const svgs = icons ? [...icons.querySelectorAll('svg')] : [];
      if (svgs.length < 3) return 'no-del-icon';
      svgs[2].dispatchEvent(new MouseEvent('click', { bubbles: true }));
      return 'clicked';
    }""",
        kw,
    )
    if r != "clicked":
        return r
    await settle(page, 1200)  # 删除弹窗渲染过渡
    c = await page.evaluate("""() => {
      const dlg = document.querySelector(
        '[class*="ant-modal"], [class*="modal" i], [class*="confirm" i], [role="dialog"]');
      if (!dlg) return 'no-dialog';
      const norm = b => (b.innerText || '').trim().replace(/\\s/g, '');
      const ok = [...dlg.querySelectorAll('button')].find(b => norm(b) === '确定');
      if (!ok) return 'no-ok-btn';
      ok.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      return 'confirmed';
    }""")
    if c != "confirmed":
        await page.evaluate("""() => {
          const dlg = document.querySelector(
            '[class*="ant-modal"], [class*="confirm" i], [role="dialog"]');
          if (dlg) {
            const cancel = [...dlg.querySelectorAll('button')]
              .find(b => (b.innerText || '').trim().replace(/\\s/g, '') === '取消');
            if (cancel) cancel.dispatchEvent(new MouseEvent('click', { bubbles: true }));
          }
        }""")
        return f"confirm={c}"
    await settle(page, 1000)  # 删除后列表刷新过渡
    return "deleted"


async def count_visible(page: Any) -> int:
    """当前侧边栏可见会话条目数（含虚拟滚动重复渲染，不去重）。"""
    return await page.evaluate(
        "() => [...document.querySelectorAll('[class*=\"chat-history-item\"]')].filter(e => e.offsetParent).length"
    )
