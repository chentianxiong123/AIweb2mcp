"""删秘塔（metaso.cn）网页侧边栏的历史会话。

全 JS 驱动（不用 Playwright hover/click 的 actionability 检查，避免 mask 拦截卡死）：
  每条：JS 派发 mouseover → JS 点 ⋯（MainAction.IconButton.0）→ JS 点确认框「确定」
  → 条目消失。删一条后列表前移，重新定位首条。

用法:
  ./venv/bin/python tools/del_metaso_browser_sessions.py all        # 全删
  ./venv/bin/python tools/del_metaso_browser_sessions.py 诺贝尔      # 只删标题含「诺贝尔」的
  ./venv/bin/python tools/del_metaso_browser_sessions.py --dry      # 只列出不删
"""

import sys

sys.path.insert(0, "/mnt/shared/my-project/AIweb2mcp")
import asyncio

from core.config import get_provider
from core.hub import BrowserHub


async def list_titles(page) -> list[str]:
    return await page.evaluate("""() => {
      const out = [];
      document.querySelectorAll('[class*="session-menu"] li').forEach(li => {
        const t = (li.innerText || '').trim();
        if (t.length > 1 && !out.includes(t)) out.push(t);
      });
      return out;
    }""")


async def _delete_one_js(page, kw: str) -> str:
    """JS 全驱动删一条（标题前缀 kw）。返回结果状态串。"""
    r = await page.evaluate(
        """(kw) => {
      // 1) 找条目 + 派发 mouseover（让 ⋯ 现形）
      const li = [...document.querySelectorAll('li')].find(e =>
        e.offsetParent && (e.innerText||'').trim().indexOf(kw) >= 0);
      if (!li) return 'no-li';
      const r = li.getBoundingClientRect();
      li.dispatchEvent(new MouseEvent('mouseover',
        {bubbles: true, clientX: Math.round(r.x + 40), clientY: Math.round(r.y + 14)}));
      return 'hover-ok';
    }""",
        kw,
    )
    if r == "no-li":
        return "no-li"
    await page.wait_for_timeout(800)

    # 2) 点 ⋯
    r2 = await page.evaluate(
        """(kw) => {
      const li = [...document.querySelectorAll('li')].find(e =>
        e.offsetParent && (e.innerText||'').trim().indexOf(kw) >= 0);
      const btn = li ? li.querySelector("button[data-testid='MainAction.IconButton.0']") : null;
      if (!btn || !btn.offsetParent) return 'no-btn';
      btn.click();
      return 'btn-clicked';
    }""",
        kw,
    )
    if r2 == "no-btn":
        return "no-btn"
    await page.wait_for_timeout(1500)

    # 3) 点确认框「确定」
    r3 = await page.evaluate("""() => {
      const b = [...document.querySelectorAll('[data-testid*="Button" i]')]
        .find(e => /确定/.test(e.getAttribute('data-testid') || '') && e.offsetParent);
      if (b) { b.click(); return 'confirmed'; }
      const alt = [...document.querySelectorAll('button')]
        .filter(e => e.offsetParent && (e.textContent || '').trim() === '确定');
      if (alt.length) { alt[alt.length - 1].click(); return 'confirmed-alt'; }
      return 'no-confirm';
    }""")
    if r3.startswith("no-"):
        return r3
    await page.wait_for_timeout(3000)

    # 4) 等确认框 mask 彻底消失（残留会拦截下一条）
    for _ in range(20):
        await page.evaluate("""() =>
          document.querySelectorAll('[class*="meta-dialog-mask"]')
          .length""")
        visible = await page.evaluate("""() =>
          [...document.querySelectorAll('[class*="meta-dialog-mask"]')]
          .filter(e => e.offsetParent).length""")
        if visible == 0:
            break
        await page.wait_for_timeout(400)
    else:
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(1000)
    return r3


async def main() -> int:
    arg = sys.argv[1] if len(sys.argv) > 1 else "all"
    dry = "--dry" in sys.argv
    kw = None if arg in ("all", "--dry") else arg

    hub = BrowserHub.instance()
    await hub.start()
    get_provider("metaso")
    page = await hub.ensure_page("metaso")
    await page.goto("https://metaso.cn/", wait_until="domcontentloaded")
    await page.wait_for_timeout(4500)

    titles = await list_titles(page)
    if kw:
        titles = [t for t in titles if kw in t]
        print(f"匹配 {kw!r} 的会话: {len(titles)} 条", file=sys.stderr)
    else:
        print(f"全部会话: {len(titles)} 条", file=sys.stderr)
    if not titles:
        print("没有可删的会话", file=sys.stderr)
        return 0

    if dry:
        for t in titles:
            print(f"  [dry] 将删: {t[:40]!r}", file=sys.stderr)
        print(f"\ndry 模式：{len(titles)} 条候选（未实际删除）", file=sys.stderr)
        return 0

    guard = len(titles) + 3
    deleted, failed = 0, 0
    for _ in range(guard):
        cur = [t for t in await list_titles(page) if (not kw or kw in t)]
        if not cur:
            break
        t = cur[0]
        status = await _delete_one_js(page, t[:12])
        if status.startswith("confirmed"):
            deleted += 1
            print(f"  已删: {t[:35]!r}", file=sys.stderr)
        else:
            failed += 1
            print(f"  ⚠ {status}: {t[:30]!r}", file=sys.stderr)
            # 失败就停（避免误删/卡死），让用户看状态
            break
    print(f"\n完成：删 {deleted} 条，失败 {failed} 条", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
