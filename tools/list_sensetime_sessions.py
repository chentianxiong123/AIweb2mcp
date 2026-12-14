"""只读：列出去重后的商汤侧边栏会话标题（薄封装：只调 core 统一层）。

规范：**本脚本绝不删除任何东西**（无删除调用）；展开/枚举走
core.sensetime_sidebar，页面走 core.hub。禁止在此复制实现。
删除请走 del_sensetime_browser_sessions.py（同为薄封装）。

用法（需 8789 服务常驻、登录态有效）:
  ./venv/bin/python tools/list_sensetime_sessions.py           # 全部列出
  ./venv/bin/python tools/list_sensetime_sessions.py <关键词>  # 只列标题含关键词
"""
import asyncio
import sys

sys.path.insert(0, '/mnt/shared/my-project/AIweb2mcp')
from core.hub import BrowserHub
from core.sensetime_sidebar import count_visible, visible_titles


async def main() -> None:
    kw = ""
    if len(sys.argv) >= 2 and not sys.argv[1].startswith("--"):
        kw = sys.argv[1]

    hub = BrowserHub.instance()
    await hub.start()
    page = await hub.ensure_page("sensetime")

    titles = await visible_titles(page)
    if kw:
        titles = [t for t in titles if kw in t]
    total = await count_visible(page)
    # visible_titles 已按文本去重； ×N 为虚拟滚动重复渲染的 DOM 条目数占比
    print(f"侧边栏会话（匹配 {kw!r}）：{len(titles)} 个不同会话，共 {total} 个 DOM 条目:",
          file=sys.stderr)
    for t in titles:
        print(f"  - {t[:45]}", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
