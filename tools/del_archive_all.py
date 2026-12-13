"""清空某平台（或全部）的归档会话 + 用量记账 → 从头开始。

用法:
  ./venv/bin/python /tmp/del_all_sessions.py sensetime   # 只清商汤
  ./venv/bin/python /tmp/del_all_sessions.py metaso      # 只清秘塔
  ./venv/bin/python /tmp/del_all_sessions.py all         # 全清
  ./venv/bin/python /tmp/del_all_sessions.py             # 默认全清

清的东西:
  - data/archive/<平台>/*.json   归档会话文件（保留 state.json/errors.jsonl）
  - data/usage.json             用量记账（含平台+会话统计）
  - data/sessions.json          活跃会话池（如果有）
"""
import sys, json
from pathlib import Path
import sys, os
sys.path.insert(0, '/mnt/shared/my-project/AIweb2mcp')
import core.archive as archive_mod
from core.config import DATA_DIR

ARCHIVE_DIR = archive_mod.ARCHIVE_DIR
USAGE_FILE = archive_mod.USAGE_FILE

targets = sys.argv[1] if len(sys.argv) > 1 else "all"
platforms = []
if targets == "all":
    if ARCHIVE_DIR.exists():
        platforms = [d.name for d in ARCHIVE_DIR.iterdir() if d.is_dir()]
    else:
        platforms = []
else:
    platforms = [targets]

print(f"清空目标: {platforms or '(无归档目录)'}", file=sys.stderr)
for p in platforms:
    d = ARCHIVE_DIR / p
    if not d.exists():
        print(f"  {p}: 无归档目录，跳过", file=sys.stderr)
        continue
    files = list(d.glob("*.json"))
    # 保留 state.json / errors.jsonl，只删会话文件
    session_files = [f for f in files if f.name not in ("state.json",)]
    for f in session_files:
        f.unlink()
        print(f"  删 {p}/{f.name}", file=sys.stderr)

# 清 usage.json
if USAGE_FILE.exists():
    usage = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
    if targets == "all":
        usage.clear()
    else:
        usage.pop(targets, None)
        # 同时清 sessions 子结构（如果有）
    USAGE_FILE.write_text(json.dumps(usage, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  usage.json 清空 {targets}", file=sys.stderr)
else:
    print("  usage.json 不存在，跳过", file=sys.stderr)

# sessions.json 清空
sessions_file = DATA_DIR / "sessions.json"
if sessions_file.exists():
    sessions_file.write_text("{}", encoding="utf-8")
    print("  sessions.json 清空", file=sys.stderr)

print("done", file=sys.stderr)
