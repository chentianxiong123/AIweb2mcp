"""只读：列出并去重商汤网页侧边栏的历史会话标题。

与 del_sensetime_browser_sessions.py 分离：
  - 本脚本**绝不删除任何东西**（无删除代码、无确认框、无二次确认），只读。
  - 删除请走 del_sensetime_browser_sessions.py。

用法（需 8789 服务常驻、登录态有效；或服务停时本脚本自起）:
  ./venv/bin/python tools/list_sensetime_sessions.py           # 全部列出+去重
  ./venv/bin/python tools/list_sensetime_sessions.py <关键词>  # 只列标题含关键词
"""
import sys
import asyncio

sys.path.insert(0, '/mnt/shared/my-project/AIweb2mcp')
from core.hub import BrowserHub
from core.config import get_provider, get_headless
from core.drivers import get_driver

SIDEBAR_ITEM = '[class*="chat-history-item"]'


async def _open_sidebar(page) -> None:
    remain = await page.evaluate(f"""() => {{
      return [...document.querySelectorAll('{SIDEBAR_ITEM}')].filter(e => e.offsetParent).length;
    }}""")
    if remain > 0:
        return
    await page.mouse.click(30, 68)
    await page.wait_for_timeout(2500)


async def main() -> None:
    kw = ""
    if len(sys.argv) >= 2 and not sys.argv[1].startswith("--"):
        kw = sys.argv[1]

    hub = BrowserHub.instance()
    await hub.start()
    p = get_provider("sensetime")
    page = await hub.ensure_page("sensetime")
    drv = get_driver("sensetime")(page, p, headless=get_headless())
    for _ in range(20):
        if await drv.pick_input() is not None:
            break
        await page.wait_for_timeout(1000)

    await _open_sidebar(page)
    raw = await page.evaluate(f"""(kw) => {{
      const out = [];
      document.querySelectorAll('{SIDEBAR_ITEM}').forEach(e => {{
        if (!e.offsetParent) return;
        const c = e.querySelector('[class*="content"]');
        const t = c ? (c.innerText||'').trim() : (e.innerText||'').trim();
        if (t.length > 1 && (!kw || t.indexOf(kw) >= 0)) out.push(t.slice(0, 45));
      }});
      return out;
    }}""", kw)

    total = len(raw)
    uniq = list(dict.fromkeys(t.split('\n')[0] for t in raw))
    print(f"侧边栏会话（匹配 {kw!r}）：{len(uniq)} 个不同会话，共 {total} 个条目:", file=sys.stderr)
    for t in uniq:
        n = raw.count(t)
        print(f"  - {t}" + (f"  (×{n})" if n > 1 else ""), file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
