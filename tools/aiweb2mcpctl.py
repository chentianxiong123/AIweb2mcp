"""aiweb2mcpctl — AIweb2mcp 的运维控制 CLI（给 AI/人维护本项目用）。

设计原则：
- **只读命令零副作用**（doctor/status/platforms/config 默认不写任何文件）
- 写操作一律显式子命令 + 明确提示（不搞"顺手删了"）
- 不碰真实数据目录，除非命令明说（--yes 才批量删）
- 退出码：0=正常，1=有检查项不通过，2=用法错误

常用：
    ./venv/bin/python tools/aiweb2mcpctl.py doctor        # 环境自检（给 AI 部署前先跑）
    ./venv/bin/python tools/aiweb2mcpctl.py status        # 服务/浏览器/闸门状态
    ./venv/bin/python tools/aiweb2mcpctl.py platforms     # 平台清单（档位/选型）
    ./venv/bin/python tools/aiweb2mcpctl.py config list   # 全局设置
    ./venv/bin/python tools/aiweb2mcpctl.py config get archive_page_delay_ms
    ./venv/bin/python tools/aiweb2mcpctl.py config set api_request_delay_ms 1500
    ./venv/bin/python tools/aiweb2mcpctl.py archive list --platform doubao --limit 2
    ./venv/bin/python tools/aiweb2mcpctl.py archive start --platform doubao --limit 1
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

DEFAULT_BASE = os.environ.get("AIWEB2MCP_URL", "http://127.0.0.1:8789")


# ───────────────────────── HTTP 小工具 ─────────────────────────
def http_json(base: str, path: str, method: str = "GET", body: dict | None = None) -> tuple[int, object]:
    """调管理台 API。返回 (status, parsed_body)。连不上 → (0, 错误说明)。"""
    url = f"{base.rstrip('/')}{path}"
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                return r.status, json.loads(raw)
            except json.JSONDecodeError:
                return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, raw
    except Exception as e:
        return 0, f"连不上 {url}: {type(e).__name__}: {e}"


def out(obj: object, as_json: bool = True) -> None:
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))
    else:
        print(obj)


# ───────────────────────── doctor ─────────────────────────
def cmd_doctor(args: argparse.Namespace) -> int:
    """环境自检：Python/依赖/配置/契约/服务/浏览器/登录态。"""
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "", fix: str = "") -> None:
        checks.append({"check": name, "ok": ok, "detail": detail, "fix": fix})

    # ① Python
    add("python", sys.version_info >= (3, 11), f"{sys.version.split()[0]}")

    # ② 依赖
    try:
        import fastapi  # noqa: F401
        import playwright  # noqa: F401

        add("deps", True, "playwright + fastapi 已装")
    except Exception as e:
        add("deps", False, f"{type(e).__name__}: {e}", "pip install -r requirements.txt")

    # ③ 配置 + 契约
    try:
        from core.config import load_providers

        ps = load_providers()
        add("config", True, f"{len(ps)} 家平台，契约校验通过")
        models = {k: (p.models or {}).get("list") or [] for k, p in ps.items()}
        opts = {k: list((p.options or {}).keys()) for k, p in ps.items()}
        n_models = sum(1 for v in models.values() if v)
        n_opts = sum(1 for v in opts.values() if v)
        add("models", True, f"有档位的平台 {n_models} 家 / 有选型 {n_opts} 家")
    except Exception as e:
        add("config", False, f"{type(e).__name__}: {e}", "检查 platforms_data.json")

    # ④ 系统 Chrome（本项目必须用系统 Chrome，Playwright 自带 chromium 无 GPU）
    try:
        from core.browser import channel

        ch = channel()
        add("browser_channel", bool(ch), str(ch))
    except Exception as e:
        add("browser_channel", False, f"{type(e).__name__}: {e}", "装 google-chrome-stable / msedge")

    # ⑤ 服务
    st, body = http_json(args.base, "/api/platforms")
    if st == 200:
        n_plat = len(body) if isinstance(body, list) else "?"
        add("service", True, f"{args.base} 正常（{n_plat} 平台）")
    else:
        port = args.base.rsplit(":", 1)[-1]
        add("service", False, str(body)[:160], f"启动：./venv/bin/python ui_server.py --port {port}")

    # ⑥ 浏览器服务 + 登录态（服务在才查）
    if st == 200:
        bst, bbody = http_json(args.base, "/api/browser/status")
        running = isinstance(bbody, dict) and bbody.get("running")
        # 浏览器**未启动不是部署失败**（只是当前状态；归档时它反而必须停）
        add("browser", True, "运行中" if running else "未启动（归档时必须停，属正常状态）")
        logged = [p["key"] for p in body if isinstance(p, dict) and p.get("logged_in")] \
            if isinstance(body, list) else []
        who = "、".join(logged) if logged else "（无）"
        add("login_state", bool(logged), f"已登录：{who}", "管理台点「登录」完成扫码")
    else:
        add("browser", False, "服务未起，跳过", "先起服务")

    ok = all(c["ok"] for c in checks)
    out({"ok": ok, "checks": checks}, args.json)
    return 0 if ok else 1


# ───────────────────────── status / platforms / config ─────────────────────────
def cmd_status(args: argparse.Namespace) -> int:
    st, body = http_json(args.base, "/api/browser/status")
    if st != 200:
        out({"error": "服务不可达", "detail": str(body)[:200]}, args.json)
        return 1
    gate = http_json(args.base, "/api/gate/status")[1]
    out({"browser": body, "gate": gate}, args.json)
    return 0


def cmd_platforms(args: argparse.Namespace) -> int:
    st, body = http_json(args.base, "/api/platforms")
    if st != 200:
        out({"error": "服务不可达", "detail": str(body)[:200]}, args.json)
        return 1
    rows = []
    for p in body if isinstance(body, list) else []:
        key = p.get("key")
        rows.append({
            "key": key,
            "name": p.get("name"),
            "enabled": p.get("enabled"),
            "logged_in": p.get("logged_in"),
            "models": p.get("models") or [],
            "options": list((http_json(args.base, f"/api/platforms/{key}/options")[1] or {}).keys()),
        })
    out(rows, args.json)
    return 0


def cmd_config_list(args: argparse.Namespace) -> int:
    st, body = http_json(args.base, "/api/settings")
    if st != 200:
        out({"error": "服务不可达", "detail": str(body)[:200]}, args.json)
        return 1
    out(body, args.json)
    return 0


def cmd_config_get(args: argparse.Namespace) -> int:
    st, body = http_json(args.base, "/api/settings")
    if st != 200:
        out({"error": "服务不可达", "detail": str(body)[:200]}, args.json)
        return 1
    val = (body or {}).get(args.key)
    if val is None and args.key not in (body or {}):
        out({"error": f"没有这个设置项：{args.key}"}, args.json)
        return 2
    out({args.key: val}, args.json)
    return 0


def cmd_config_set(args: argparse.Namespace) -> int:
    try:
        val = json.loads(args.value)
    except json.JSONDecodeError:
        val = args.value
    st, body = http_json(args.base, "/api/settings", "POST", {args.key: val})
    if st != 200:
        out({"error": "设置失败", "detail": str(body)[:200]}, args.json)
        return 1
    out({"ok": True, args.key: (body or {}).get(args.key)}, args.json)
    return 0


# ───────────────────────── archive ─────────────────────────
def cmd_archive_list(args: argparse.Namespace) -> int:
    st, body = http_json(args.base, f"/api/archive/records?platform={args.platform}&limit={args.limit}")
    if st != 200:
        out({"error": "读取失败", "detail": str(body)[:200]}, args.json)
        return 1
    rows = body if isinstance(body, list) else []
    # 摘要（不整包倒出来）
    brief = [{
        "session_id": r.get("session_id"),
        "title": (r.get("title") or "")[:40],
        "messages": len(r.get("messages") or []),
        "complete": (r.get("extraction") or {}).get("complete"),
    } for r in rows]
    out({"count": len(rows), "records": brief}, args.json)
    return 0


def cmd_archive_start(args: argparse.Namespace) -> int:
    st, body = http_json(args.base, "/api/archive/start", "POST", {"platform": args.platform, "limit": args.limit})
    if st != 200:
        out({"error": "启动失败", "detail": str(body)[:300]}, args.json)
        return 1
    out(body, args.json)
    return 0


def cmd_archive_status(args: argparse.Namespace) -> int:
    st, body = http_json(args.base, "/api/archive/status")
    if st != 200:
        out({"error": "读取失败", "detail": str(body)[:200]}, args.json)
        return 1
    jobs = (body or {}).get("jobs") or []
    out({"jobs": [{
        "job_id": j.get("job_id"), "platform": j.get("platform"), "stage": j.get("stage"),
        "total": j.get("total"), "done": j.get("done"), "failed": j.get("failed"),
        "status": j.get("status"), "error": j.get("error"),
    } for j in jobs]}, args.json)
    return 0


# ───────────────────────── main ─────────────────────────
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aiweb2mcpctl", description="AIweb2mcp 运维控制 CLI")
    p.add_argument("--base", default=DEFAULT_BASE, help=f"管理台地址（默认 {DEFAULT_BASE}）")
    p.add_argument("--json", action="store_true", default=True, help="输出 JSON（默认）")
    p.add_argument("--text", dest="json", action="store_false", help="人类可读输出")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("doctor", help="环境自检（部署前先跑）")
    d.set_defaults(func=cmd_doctor)

    s = sub.add_parser("status", help="服务/浏览器/闸门状态")
    s.set_defaults(func=cmd_status)

    pl = sub.add_parser("platforms", help="平台清单（档位/选型/登录态）")
    pl.set_defaults(func=cmd_platforms)

    c = sub.add_parser("config", help="全局设置读写")
    csub = c.add_subparsers(dest="sub", required=True)
    cl = csub.add_parser("list", help="列出全部")
    cl.set_defaults(func=cmd_config_list)
    cg = csub.add_parser("get", help="读一项")
    cg.add_argument("key")
    cg.set_defaults(func=cmd_config_get)
    cs = csub.add_parser("set", help="写一项（值是 JSON 字面量）")
    cs.add_argument("key")
    cs.add_argument("value")
    cs.set_defaults(func=cmd_config_set)

    a = sub.add_parser("archive", help="归档（串行、慢速、limit 保护）")
    asub = a.add_subparsers(dest="sub", required=True)
    al = asub.add_parser("list", help="列归档记录（摘要）")
    al.add_argument("--platform", required=True)
    al.add_argument("--limit", type=int, default=20)
    al.set_defaults(func=cmd_archive_list)
    ast = asub.add_parser("start", help="启动归档（浏览器须先停）")
    ast.add_argument("--platform", required=True)
    ast.add_argument("--limit", type=int, default=1, help="归档条数上限（0=不限，默认 1）")
    ast.set_defaults(func=cmd_archive_start)
    astt = asub.add_parser("status", help="归档任务状态")
    astt.set_defaults(func=cmd_archive_status)

    return p


def main() -> int:
    args = build_parser().parse_args()
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        print("已中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
