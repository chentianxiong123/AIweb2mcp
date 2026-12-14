"""删商汤侧边栏的历史会话（薄封装：只调 core 统一层，不自带实现）。

规范：浏览器启动走 core.hub，侧边栏展开/枚举/删除走 core.sensetime_sidebar，
本文件只负责命令行参数（关键词/all/--dry）→ 调用统一层 → 汇报结果。
禁止在此复制选择器、坐标或弹窗逻辑。

用法（需 8789 服务常驻、登录态有效）:
  ./venv/bin/python tools/del_sensetime_browser_sessions.py all       # 全删
  ./venv/bin/python tools/del_sensetime_browser_sessions.py 诺贝尔    # 只删标题含「诺贝尔」
  ./venv/bin/python tools/del_sensetime_browser_sessions.py --dry     # 只列出不删
"""

import asyncio
import sys

sys.path.insert(0, "/mnt/shared/my-project/AIweb2mcp")
from core.hub import BrowserHub
from core.sensetime_sidebar import count_visible, delete_one, ensure_side_open, visible_titles


async def main() -> None:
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
    page = await hub.ensure_page("sensetime")

    await ensure_side_open(page)
    titles = [t for t in await visible_titles(page) if not kw or kw in t]
    print(f"侧边栏会话（匹配 {kw!r}）共 {len(titles)} 条:", file=sys.stderr)
    for t in titles:
        print(f"  - {t[:45]}", file=sys.stderr)

    if dry:
        print("--dry 模式，不删", file=sys.stderr)
        return

    deleted = 0
    for _ in range(200):
        remain = await count_visible(page)
        if remain == 0:
            break
        r = await delete_one(page, kw)
        if r == "deleted":
            deleted += 1
        else:
            print(f"  停止：{r}", file=sys.stderr)
            break
    print(f"已删 {deleted} 条，剩余 {await count_visible(page)} 条", file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(main())
