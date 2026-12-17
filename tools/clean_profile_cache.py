"""清理 Chrome profile 缓存 —— 控制 profile 膨胀（**不碰登录态**）。

用法：
    python tools/clean_profile_cache.py            # 干跑（只报告，不删）
    python tools/clean_profile_cache.py --apply    # 真删（Chrome 运行时自动拒绝）
    python tools/clean_profile_cache.py --apply --include-history   # 连浏览历史一起清

逻辑在 core/profile_cleanup.py（白名单 + 运行中拒绝 + 保护名单双保险）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

from core.config import profile_dir  # noqa: E402
from core.profile_cleanup import clean_cache, human  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="清理 Chrome profile 缓存（不碰登录态）")
    ap.add_argument("--apply", action="store_true", help="真删（默认干跑，只报告）")
    ap.add_argument("--include-history", action="store_true", help="连浏览历史一起清（不影响登录态）")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    args = ap.parse_args()

    root = Path(profile_dir())
    if not root.exists():
        print(f"profile 目录不存在：{root}", file=sys.stderr)
        return 2

    rep = clean_cache(root, apply=args.apply, include_history=args.include_history)

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 1 if rep.get("skipped") else 0

    print(f"profile：{rep['profile']}")
    print(f"清理前：{human(rep['before'])}   清理后：{human(rep['after'])}   释放：{human(rep['freed'])}")
    if rep.get("skipped"):
        print(f"\n⛔ {rep['skipped']}")
        return 1
    if not args.apply:
        print("\n（干跑模式，未删除任何东西。加 --apply 真删）\n")
    for d in rep["items"]:
        mark = "✓删" if d["deleted"] else ("· " if not args.apply else "✗")
        err = f"  [{d.get('error')}]" if d.get("error") else ""
        print(f"  {mark} {d['kind']:8} {d['path']:45} {human(d['freed']):>8}{err}")
    if args.apply:
        print("\n✓ 已清理（登录态目录未触碰）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
