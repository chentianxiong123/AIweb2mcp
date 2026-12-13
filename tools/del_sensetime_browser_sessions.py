"""删商汤商量（chat.sensetime.com）网页侧边栏的历史会话。

商汤 DOM 结构与秘塔不同：
  - 侧边栏默认**折叠**（会话列表不渲染），需先点左上角展开箭头（x≈30,y≈68）
  - 会话条目：.chat-history-item（标题 .chat-history-item-content）
  - 每条 3 个图标 svg：[0]=置顶 [1]=重命名 [2]=删除（垃圾桶）
  - 点删除弹 ant-modal 确认框，按钮「取 消 / 确 定」

全 JS 驱动（dispatchEvent 绕 ant-modal mask 拦截，避免 Playwright 卡死）：
  循环：点首条 svg[2] 删除 → 点确认「确 定」→ 列表前移 → 重定位首条，直到清空。

用法（需 8789 服务常驻、登录态有效）:
  ./venv/bin/python tools/del_sensetime_browser_sessions.py all       # 全删
  ./venv/bin/python tools/del_sensetime_browser_sessions.py 诺贝尔    # 只删标题含「诺贝尔」
  ./venv/bin/python tools/del_sensetime_browser_sessions.py --dry     # 只列出不删
"""
import sys
import asyncio

sys.path.insert(0, '/mnt/shared/my-project/AIweb2mcp')
from core.hub import BrowserHub
from core.config import get_provider, get_headless
from core.drivers import get_driver

SIDEBAR_ITEM = '[class*="chat-history-item"]'


async def _open_sidebar(page) -> None:
    """侧边栏折叠时点左上角展开箭头（x≈30,y≈68），展开会话列表。"""
    # 先判断是否已展开（有可见会话条目）
    remain = await page.evaluate(f"""() => {{
      return [...document.querySelectorAll('{SIDEBAR_ITEM}')].filter(e => e.offsetParent).length;
    }}""")
    if remain > 0:
        return  # 已展开
    await page.mouse.click(30, 68)
    await page.wait_for_timeout(2500)


async def list_titles(page, kw: str = "") -> list[str]:
    """列出侧边栏会话标题（kw 非空时过滤）。"""
    await _open_sidebar(page)
    d = await page.evaluate(f"""(kw) => {{
      const out = [];
      document.querySelectorAll('{SIDEBAR_ITEM}').forEach(e => {{
        if (!e.offsetParent) return;
        const c = e.querySelector('[class*="content"]');
        const t = c ? (c.innerText||'').trim() : (e.innerText||'').trim();
        if (t.length > 1 && (!kw || t.indexOf(kw) >= 0)) out.push(t.slice(0, 45));
      }});
      return out;
    }}""", kw)
    return d


async def _count(page) -> int:
    return await page.evaluate(f"""() => {{
      return [...document.querySelectorAll('{SIDEBAR_ITEM}')].filter(e => e.offsetParent).length;
    }}""")


async def _del_one(page, kw: str) -> str:
    """删一条（kw 匹配标题；空 = 首条）。返回状态。"""
    r = await page.evaluate(f"""(kw) => {{
      const items = [...document.querySelectorAll('{SIDEBAR_ITEM}')].filter(e => e.offsetParent);
      const it = kw
        ? items.find(e => {{ const c = e.querySelector('[class*="content"]'); return (c ? (c.innerText||'').trim() : (e.innerText||'').trim()).indexOf(kw) >= 0; }})
        : items[0];
      if (!it) return 'no-item';
      const icons = it.querySelector('[class*="chat-history-item-icons"]');
      const svgs = icons ? [...icons.querySelectorAll('svg')] : [];
      if (svgs.length < 3) return 'no-del-icon';
      svgs[2].dispatchEvent(new MouseEvent('click', {{bubbles: true}}));
      return 'clicked';
    }}""", kw)
    if r != 'clicked':
        return r
    await page.wait_for_timeout(1200)
    # 点确认「确 定」
    c = await page.evaluate("""() => {
      const dlg = document.querySelector('[class*="ant-modal"] , [class*="modal" i], [class*="confirm" i], [role="dialog"]');
      if (!dlg) return 'no-dialog';
      const ok = [...dlg.querySelectorAll('button')].find(b => (b.innerText||'').trim().replace(/\\s/g,'') === '确定');
      if (!ok) return 'no-ok-btn';
      ok.dispatchEvent(new MouseEvent('click', {bubbles: true}));
      return 'confirmed';
    }""")
    if c != 'confirmed':
        # 关弹窗（取消）避免卡住
        await page.evaluate("""() => {
          const dlg = document.querySelector('[class*="ant-modal"], [class*="confirm" i], [role="dialog"]');
          if (dlg) {
            const cancel = [...dlg.querySelectorAll('button')].find(b => (b.innerText||'').trim().replace(/\\s/g,'') === '取消');
            if (cancel) cancel.dispatchEvent(new MouseEvent('click', {bubbles: true}));
          }
        }""")
        return f'confirm={c}'
    await page.wait_for_timeout(1000)
    return 'deleted'


async def main():
    kw = ""
    dry = False
    for a in sys.argv[1:]:
        if a == "--dry":
            dry = True
        elif a == "all":
            kw = ""
        else:
            kw = a

    hub = BrowserHub.instance()
    await hub.start()
    p = get_provider("sensetime")
    page = await hub.ensure_page("sensetime")
    drv = get_driver("sensetime")(page, p, headless=get_headless())
    for i in range(20):
        if await drv.pick_input() is not None:
            break
        await page.wait_for_timeout(1000)

    titles = await list_titles(page, kw)
    print(f"侧边栏会话（匹配 {kw!r}）共 {len(titles)} 条:", file=sys.stderr)
    for t in titles:
        print(f"  - {t}", file=sys.stderr)

    if dry:
        print("--dry 模式，不删", file=sys.stderr)
        return

    deleted = 0
    for _ in range(200):
        remain = await _count(page)
        if remain == 0:
            break
        r = await _del_one(page, kw)
        if r == 'deleted':
            deleted += 1
        else:
            print(f"  停止：{r}", file=sys.stderr)
            break
    print(f"已删 {deleted} 条，剩余 {await _count(page)} 条", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
