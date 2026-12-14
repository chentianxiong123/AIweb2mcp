"""删单个商汤会话（按 title 哈希定位 sid）→ 调 ui_server API。

用法: ./venv/bin/python /tmp/del_session.py <title关键词>
"""
import json
import sys
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8789"
kw = sys.argv[1] if len(sys.argv) > 1 else ""

def get(path):
    return json.loads(urllib.request.urlopen(BASE + path, timeout=30).read())

def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    return json.loads(urllib.request.urlopen(req, timeout=60).read())

# 列出商汤会话
recs = get("/api/archive/records?platform=sensetime&limit=200")
print(f"商汤归档会话 {len(recs)} 条:", file=sys.stderr)
for r in recs:
    print(f"  [{kw and '★' or ' '}] {r.get('title','')[:50]}", file=sys.stderr)

if not kw:
    print("\n用法: 传 title 关键词精确删单条（见下方候选）", file=sys.stderr)
    sys.exit(1)

target = [r for r in recs if kw in (r.get("title") or "")]
if not target:
    print(f"没找到含 {kw!r} 的会话", file=sys.stderr); sys.exit(1)
for t in target:
    r = post("/api/archive/delete", {"platform": "sensetime", "session_id": t["session_id"]})
    print(f"删 {t.get('title','')[:40]!r} -> {r}", file=sys.stderr)
