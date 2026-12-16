"""删千问(qianwen)网页侧边栏的历史会话。

千问删除入口（2026-12-16 活页面实测）：条目悬停出右侧 icon 按钮 →
菜单「删除此对话」→ 需点确认（文案以实测为准，脚本按「删除」文本匹配）。

用法（需 8789 服务常驻、项目浏览器在跑、千问已登录）:
  ./venv/bin/python tools/del_qwen_browser_sessions.py --dry          # 只列出
  ./venv/bin/python tools/del_qwen_browser_sessions.py 7739           # 只删标题含 7739
  ./venv/bin/python tools/del_qwen_browser_sessions.py all            # 全删（慎用）

默认行为：带关键词才删；带 all 才全删；不带参数 = 只列出（防误删）。
"""

import asyncio
import sys

sys.path.insert(0, "/mnt/shared/my-project/AIweb2mcp")
from core.hub import BrowserHub


async def visible_titles(page) -> list[str]:
    return await page.evaluate(
        """() => [...document.querySelectorAll('div.group')]
            .map(e => (e.innerText||'').trim().split('\\n')[0]).filter(Boolean)"""
    )


async def delete_one_matching(page, kw: str) -> str:
    """删第一条标题含 kw 的会话：悬停→行内 icon 按钮→菜单「删除此对话」→确认「确定」。

    实测要点（2026-12-16）：必须真实 hover + Playwright click（JS dispatchEvent
    不被 React 接收、菜单不弹）；按钮必须定位到悬停行内（div.group:has-text），
    全局第一个 button 会点错行；确认键文案是「确定」不是「删除」。
    删除后残留弹框遮罩会挡 hover——每轮先 Escape 清弹框。
    """
    # 找标题命中条目（div.group 内叶子文本含 kw）
    loc = page.get_by_text(kw, exact=False).first if kw else None
    if loc is None:
        return "no-kw"
    try:
        await loc.hover(timeout=5000)
    except Exception:
        return "hover-fail"
    await page.wait_for_timeout(600)
    # 条目内 icon 按钮（悬停浮现，定位到含 kw 的行内）
    try:
        btn = page.locator(f'div.group:has-text("{kw}") button').first
        await btn.click(timeout=5000)
    except Exception:
        return "menu-btn-fail"
    await page.wait_for_timeout(1200)
    # 菜单项「删除此对话」
    try:
        await page.get_by_text("删除此对话", exact=False).first.click(timeout=5000)
    except Exception:
        return "del-menu-fail"
    await page.wait_for_timeout(1200)
    # 确认弹框：真实按钮是「确定」（不是「删除」）
    for label in ("确定", "删除", "确认"):
        try:
            b = page.get_by_role("button", name=label).first
            if await b.count() > 0:
                await b.click(timeout=3000)
                break
        except Exception:
            continue
    await page.wait_for_timeout(1500)
    return "deleted"


async def main() -> None:
    kw = ""
    dry = False
    do_all = False
    for a in sys.argv[1:]:
        if a == "--dry":
            dry = True
        elif a == "all":
            do_all = True
            kw = ""
        else:
            kw = a

    hub = BrowserHub.instance()
    await hub.start()
    page = await hub.ensure_page("qwen")
    titles = [t for t in await visible_titles(page) if not kw or kw in t]
    print(f"千问侧边栏会话（匹配 {kw!r}）共 {len(titles)} 条:", file=sys.stderr)
    for t in titles:
        print(f"  - {t[:45]}", file=sys.stderr)

    if dry or (not kw and not do_all):
        print("--dry/未指定关键词，不删（加关键词或 all 才删）", file=sys.stderr)
        return

    deleted = 0
    for _ in range(200):
        cur = [t for t in await visible_titles(page) if not kw or kw in t]
        if not cur:
            break
        await page.keyboard.press("Escape")  # 清上一轮残留弹框遮罩（会挡 hover）
        await page.wait_for_timeout(400)
        r = await delete_one_matching(page, kw or cur[0])
        if r == "deleted":
            deleted += 1
        else:
            print(f"  停止：{r}", file=sys.stderr)
            break
    print(f"已删 {deleted} 条", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
