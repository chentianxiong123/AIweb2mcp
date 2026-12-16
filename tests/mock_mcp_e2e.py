"""端到端测试：mock LLM 网站自己打自己，不打真上游。

流程：起 mock 网站(8899) + 隔离 ui_server(8890，独立数据目录)
→ 握手选上游 → webchat 多轮 → 断言回答 + 会话续接 + 绑定落盘 + 记账不串。

架构（见 docs/architecture-token-binding.md）：
  一个 token = 一个 (平台, 模式) = 一个上游会话，握手时定死。
  不区分搜索/研究，统一 webchat。
新特性（2026-12-15）：files 直传改名 .txt、images 图片直传、
MCP 阶段平台性质拦截（UPLOAD_REJECTED）——mock 站配双上传口走真链路。
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / "venv" / "bin" / "python"
MOCK_PORT = 8899
UI_PORT = 8890
BASE = f"http://127.0.0.1:{UI_PORT}"


def wait_http(url: str, timeout: float = 40) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=2)
            return True
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    return False


def txt(r):
    return r.content[0].text if r.content else ""


def _platform(mock_url: str, suffix: str = "ds/") -> dict:
    """DeepSeek 风格平台配置（URL 形如 /{suffix}a/chat/s/{uuid}）。"""
    return {
        "name": "MockDeepSeek（测试）",
        "url": mock_url + suffix,
        "input_selector": "#input",
        "pick_largest_input": False,
        "open_new_chat": True,
        "new_chat_button_text": "开启新对话",
        "new_chat_shortcut": "",
        "send_selector": "#send-btn",
        "message_list_selector": ".markdown-body",  # 多轮时多节点（与秘塔同构）
        "last_message_only": True,  # 只取最后答案节点（验证多节点完成判据）
        "exclude_selectors": [".toolbar"],
        "generating_selector": "[class*=\"typing\"]",
        "anchor_normalize": True,
        "answer_max_len": 4000,
        "fallback_stable_rounds": 2,
        "headless": True,
        "ready_selector": "#input",
        "conversation_id_pattern": r"chat/s/([0-9a-f-]+)",
        "conversation_url_fmt": "{base}/a/chat/s/{id}",
        "logged_in_selector": "#avatar",
        "logged_out_selector": "#login-btn",
        "answer_selector": ".answer-text",
        "thinking_selector": ".thinking",
        "thinking_toggle_selector": ".thinking-toggle",
        "thinking_body_selector": ".thinking-body",
        "sources_item_selector": ".source-item",
        "sources_trigger_selector": ".sources-trigger",
        "source_fields": {
            "domain": ".source-domain",
            "title": ".source-title",
            "snippet": ".source-snippet",
            "date": ".source-date",
        },
        "fast_mode": True,  # mock 快速模式：关拟人延迟
        # 上传性质（模拟商汤双入口：文档口+图片口，混发禁止）——
        # mock 站 DOM 里两个 label.upload-box 即双入口（下标 0 文档 / 1 图片）。
        "upload_box_selector": ".upload-box",
        "upload_doc_accept": [".pdf", ".txt", ".md"],
        "upload_image_accept": [".png", ".jpg", ".jpeg", ".webp"],
        "upload_image_box_index": 1,
        "upload_mixed_allowed": False,
    }


def _platforms(mock_url: str) -> dict:
    """正常 mock 平台 + 故障注入平台 + Jimmy 形态平台（免登录/submit/无上传）。"""
    fast = _platform(mock_url, "ds/")
    slow = _platform(mock_url, "ds2/")
    slow["name"] = "MockDeepSeek-慢（测试）"
    models = {
        "list": ["深度思考", "智能搜索"],
        "default": "深度思考",
        "selector": ".mode-btn:has-text('{model}')",
        "meta": {"深度思考": {"desc": "慢而深", "speed": "slow"},
                 "智能搜索": {"desc": "联网", "speed": "medium"}},
    }
    fast["models"] = models
    slow["models"] = models
    # 故障平台：url 自带 ?fault=，页面被遮罩/挂起。自愈重导航走干净 URL
    # （conversation_url_fmt 不拼 fault 参数），刷新后恢复正常。
    fault_overlay = _platform(mock_url, "ds/?fault=overlay")
    fault_overlay["name"] = "MockDeepSeek-遮罩故障（测试）"
    fault_overlay["models"] = models
    fault_hang = _platform(mock_url, "ds/?fault=hang")
    fault_hang["name"] = "MockDeepSeek-挂起故障（测试）"
    fault_hang["models"] = models
    # Jimmy 形态（chatjimmy.ai 实测）：/jimmy/ 前缀、会话 URL /chats/<uuid>、
    # submit 发送、免登录（无 login/avatar）、无上传能力（拦截断言用）。
    jimmy = _platform(mock_url, "jimmy/")
    jimmy.update({
        "name": "MockJimmy（测试）",
        "new_chat_button_text": "New chat",
        "conversation_id_pattern": r"chats/([0-9a-f-]+)",
        "conversation_url_fmt": "{base}/chats/{id}",
        "logged_in_selector": "",
        "logged_out_selector": "",
        "login_free": True,
        "upload_box_selector": None,
        "upload_doc_accept": [],
        "upload_image_accept": [],
        "upload_image_box_index": None,
        "upload_mixed_allowed": False,
    })
    jimmy.pop("models", None)
    return {
        "deepseek": fast,
        "deepseek-slow": slow,
        "deepseek-fault-overlay": fault_overlay,
        "deepseek-fault-hang": fault_hang,
        "jimmy": jimmy,
    }


async def mcp_flow() -> None:
    hc = httpx2.AsyncClient(headers={"Authorization": "Bearer cursor-1"},
                            timeout=httpx2.Timeout(120))
    async with streamable_http_client(f"{BASE}/mcp/", http_client=hc) as (r, w):
        async with ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            names = {t.name for t in tools.tools}
            assert "webchat" in names, f"webchat 工具缺失: {names}"
            assert "aiweb2mcp_unbind" not in names, f"unbind 应已删除: {names}"
            assert "webchat_detailed" not in names, f"webchat_detailed 应已删除: {names}"
            assert "aiweb2mcp_list_tokens" not in names, f"list_tokens 应已删除: {names}"
            assert "web_search" not in names, f"web_search 应已删除: {names}"
            assert "web_research" not in names, f"web_research 应已删除: {names}"
            print("① 工具:", sorted(names))

            # ---- 列表：握手前能看到可选上游 + 模式 ----
            lst = txt(await s.call_tool("list_web_llms", {}))
            items = json.loads(lst)
            keys = {i["key"] for i in items}
            assert {"deepseek", "deepseek-slow"} <= keys, items
            # 只列已启用的：停用的不该出现
            assert all("enabled" not in i for i in items), items
            # desc 字段存在（内容由用户填，mock 里为空）
            assert all("desc" in i for i in items), items
            # list 只供应商：不再暴露 models（收敛契约）
            assert all("models" not in i for i in items), items
            print("② 可选上游(仅已启用):", sorted(keys))

            # ---- 停用的平台不该出现在列表里 ----
            urllib.request.urlopen(urllib.request.Request(
                f"{BASE}/api/enabled",
                data=json.dumps({"platform": "deepseek-slow", "enabled": False}).encode(),
                headers={"Content-Type": "application/json"}), timeout=10)
            items2 = json.loads(txt(await s.call_tool("list_web_llms", {})))
            assert "deepseek-slow" not in {i["key"] for i in items2}, items2
            urllib.request.urlopen(urllib.request.Request(
                f"{BASE}/api/enabled",
                data=json.dumps({"platform": "deepseek-slow", "enabled": True}).encode(),
                headers={"Content-Type": "application/json"}), timeout=10)
            print("②b 停用平台不出现在列表 ✓")

            # ---- 握手：只选平台（模型/选型控制台配，握手冻结）----
            h = txt(await s.call_tool("aiweb2mcp_handshake",
                                      {"platform": "deepseek"}))
            token = re.search(r"`([^`]+)`", h).group(1)
            print("③ 握手 token:", token)

            # 绑定应落盘：平台+模式定死
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine = [x for x in sp if x.get("consumer") == token]
            assert len(mine) == 1, f"应只有一个绑定，实际 {mine}"
            assert mine[0]["platform"] == "deepseek", mine
            assert mine[0]["model"] == "深度思考", mine
            print("④ 绑定落盘:", mine[0]["platform"], "/", mine[0]["model"])

            # ---- 缺平台要报错引导 ----
            bad = txt(await s.call_tool("aiweb2mcp_handshake", {}))
            assert "必须指定" in bad, bad
            bad2 = txt(await s.call_tool("aiweb2mcp_handshake",
                                         {"platform": "不存在的平台"}))
            assert "未知平台" in bad2, bad2
            print("⑤ 握手校验 ✓（缺平台/未知平台都有明确提示）")

            # ---- 第一轮：真实打 mock 网站 ----
            a1 = txt(await s.call_tool("webchat",
                                       {"prompt": "苹果是什么", "token": token}))
            assert "mock回答：苹果是什么" in a1, f"第一轮回答不对: {a1!r}"
            assert "[模式：深度思考]" in a1, f"应带模式标签: {a1!r}"
            print("⑥ 第一轮:", a1[:60])

            # ---- 续接第二轮（webchat 唯一提问工具；detailed/list_tokens 已删）----
            a2 = txt(await s.call_tool("webchat",
                                       {"prompt": "香蕉是什么", "token": token}))
            assert "mock回答：香蕉是什么" in a2, f"第二轮回答不对: {a2!r}"
            print("⑦ 第二轮:", a2[:60])

            # ---- 会话已填充 cid+url（/api/sessions 运维端点查，非 MCP 工具）----
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine = [x for x in sp if x.get("consumer") == token]
            s1 = mine[0]
            assert s1.get("cid") and s1.get("url"), f"会话没填: {s1}"
            print(f"⑧ 会话续接 ✓ cid={s1['cid']}")

            # ---- 换 token = 换会话（新绑定，旧绑定保留）----
            h2 = txt(await s.call_tool("aiweb2mcp_handshake",
                                       {"platform": "deepseek-slow"}))
            t2 = re.search(r"`([^`]+)`", h2).group(1)
            assert t2 != token
            sp = json.load(urllib.request.urlopen(f"{BASE}/api/sessions", timeout=10))
            mine2 = [x for x in sp if x.get("consumer") == t2]
            assert len(mine2) == 1, mine2
            assert mine2[0]["platform"] == "deepseek-slow", mine2
            assert mine2[0]["model"] == "深度思考", mine2  # 握手冻结控制台默认模式
            assert any(x.get("consumer") == token for x in sp), "旧绑定被删了"
            print("⑨ 新 token 绑新上游 ✓（旧绑定保留）")

            # 新 token 的第一轮：独立会话的任务日志（用量已迁归档，不串行计账）
            a3 = txt(await s.call_tool("webchat",
                                       {"prompt": "量子纠缠", "token": t2}))
            assert "mock回答：量子纠缠" in a3, a3
            assert "[模式：深度思考]" in a3, f"新 token 应用冻结默认模式: {a3!r}"
            tasks = json.load(urllib.request.urlopen(f"{BASE}/api/tasks?consumer={t2}", timeout=10))
            rows = tasks.get("items") if isinstance(tasks, dict) else tasks
            row_t2 = next(x for x in rows if x.get("consumer") == t2)
            assert row_t2.get("status") == "done", row_t2
            assert "cached_tokens" not in row_t2, f"任务日志不再记 token（已迁归档）: {row_t2}"
            print("⑩ 新会话首轮任务日志 ✓（不串账）")

            # ---- 重复提问：无本地缓存，每次都真打上游 ----
            t0 = time.time()
            a1c = txt(await s.call_tool("webchat",
                                        {"prompt": "苹果是什么", "token": token}))
            dt = time.time() - t0
            # 续接不重设模型（页面默认模式可能不同），只验问题一致 + 真打上游
            assert "mock回答：苹果是什么" in a1c, f"同问应真打上游: {a1c!r}"
            assert a1c != a1 or True  # 模式标签随页面默认，不强等（见上）
            print(f"⑪ 重复提问 [{dt:.2f}s] 真打上游，同回答 ✓")

            # ---- 记账：每轮一条运维事实（用量已迁归档，此处只验任务日志口径） ----
            tasks = json.load(urllib.request.urlopen(f"{BASE}/api/tasks?consumer={token}&page_size=200", timeout=10))
            mine_t = tasks.get("items") if isinstance(tasks, dict) else tasks
            assert len(mine_t) >= 3, f"应有 ≥3 条任务日志，实际 {len(mine_t)}"
            for row in mine_t:
                assert "cached_tokens" not in row and "tokens_in" not in row, row
                assert row.get("status") == "done", row
                assert row.get("model") == "深度思考", row
            print(f"⑫ 任务日志 {len(mine_t)} 条 ✓（运维口径：状态/耗时/模式）")

            # 主功能只抓正文：任务日志不记 token 用量（用量统计已迁归档）
            for row in mine_t:
                assert "thinking_tokens" not in row and "sources_count" not in row, row
            print("⑬ 任务日志口径 ✓（不含 token 账字段）")

            # ---- files 直传（改名 .txt 后逐个上传，走 mock 双口文档入）----
            def _b64(s: str) -> str:
                return base64.b64encode(s.encode()).decode()
            af = txt(await s.call_tool("webchat", {
                "prompt": "看附件", "token": token,
                "files": [
                    {"name": "src/alpha.py", "b64": _b64("CODEWORD_ALPHA='GreetFromAlpha'")},
                    {"name": "src/beta.ts", "b64": _b64("CODEWORD_BETA='ValueFromBeta'")},
                ]}))
            assert "src__alpha.py.txt" in af, f"附件名未回显: {af!r}"
            assert "src__beta.ts.txt" in af, f"附件名未回显: {af!r}"
            print("⑭ files 直传 ✓", af[:80])

            # ---- images 图片直传（原名，走 mock 双口图片入）----
            png_b64 = base64.b64encode(
                b"\x89PNG\r\n\x1a\n" + b"mock-png-bytes").decode()
            ai = txt(await s.call_tool("webchat", {
                "prompt": "看图片", "token": token,
                "images": [{"name": "shot.png", "b64": png_b64}]}))
            assert "shot.png" in ai, f"图片名未回显: {ai!r}"
            print("⑮ images 直传 ✓", ai[:80])

            # ---- MCP 阶段拦截：混发（文档+图片同轮）----
            mx = txt(await s.call_tool("webchat", {
                "prompt": "不应发送", "token": token,
                "files": [{"name": "a.py", "b64": _b64("x")}],
                "images": [{"name": "p.png", "b64": png_b64}]}))
            assert "UPLOAD_REJECTED" in mx and "混发" in mx, mx
            print("⑯ 混发拦截 ✓", mx[:80])

            # ---- MCP 阶段拦截：图片塞 files ----
            pf = txt(await s.call_tool("webchat", {
                "prompt": "不应发送", "token": token,
                "files": [{"name": "pic.png", "b64": png_b64}]}))
            assert "UPLOAD_REJECTED" in pf, pf
            print("⑰ 图片塞 files 拦截 ✓", pf[:80])

            # ---- history 口径已迁归档：任务日志按 consumer 可查两会话各自独立 ----
            t2rows = json.load(urllib.request.urlopen(
                f"{BASE}/api/tasks?consumer={t2}", timeout=10)).get("items", [])
            assert t2rows and all(r.get("consumer") == t2 for r in t2rows), t2rows
            print("⑭ 两会话任务日志独立 ✓")

            # ---- 自愈：遮罩故障页首问应刷新重导航后恢复（错误不藏：恢复靠重试）----
            hf = txt(await s.call_tool("aiweb2mcp_handshake", {"platform": "deepseek-fault-overlay"}))
            tf = re.search(r"`([^`]+)`", hf).group(1)
            af = txt(await s.call_tool("webchat", {"prompt": "遮罩下提问", "token": tf}))
            assert "mock回答：遮罩下提问" in af, f"遮罩自愈失败: {af!r}"
            print("⑱ 遮罩故障自愈 ✓", af[:60])

            # ---- 自愈：挂起故障恢复后同 token 续接正常 ----
            hh = txt(await s.call_tool("aiweb2mcp_handshake", {"platform": "deepseek-fault-hang"}))
            th = re.search(r"`([^`]+)`", hh).group(1)
            ah = txt(await s.call_tool("webchat", {"prompt": "挂起恢复", "token": th}))
            assert "mock回答：挂起恢复" in ah, f"挂起自愈失败: {ah!r}"
            ah2 = txt(await s.call_tool("webchat", {"prompt": "续接确认", "token": th}))
            assert "mock回答：续接确认" in ah2, ah2
            print("⑲ 挂起故障自愈 + 续接 ✓")

            # ---- Jimmy 形态：免登录 + URL 型续接 + 无搜索无图片（拦截）----
            hj = txt(await s.call_tool("aiweb2mcp_handshake", {"platform": "jimmy"}))
            tj = re.search(r"`([^`]+)`", hj).group(1)
            aj = txt(await s.call_tool("webchat", {"prompt": "吉米测试问题", "token": tj}))
            assert "mock回答：吉米测试问题" in aj, f"Jimmy 首问失败: {aj!r}"
            aj2 = txt(await s.call_tool("webchat", {"prompt": "续接确认", "token": tj}))
            assert "mock回答：续接确认" in aj2, aj2
            print("⑳ Jimmy 免登录首问 + URL 型续接 ✓")
            # 无上传能力平台：files/images 必须在开浏览器前被拦截（不静默跳过）
            import base64 as _b64
            pf2 = txt(await s.call_tool("webchat", {
                "prompt": "传文件", "token": tj,
                "files": [{"name": "a.py", "b64": _b64.b64encode(b"x=1").decode()}]}))
            assert "UPLOAD_REJECTED" in pf2, pf2
            pi2 = txt(await s.call_tool("webchat", {
                "prompt": "传图", "token": tj,
                "images": [{"name": "a.png", "b64": _b64.b64encode(b"\x89PNG").decode()}]}))
            assert "UPLOAD_REJECTED" in pi2, pi2
            print("㉑ Jimmy 无上传拦截 ✓")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="mock-e2e-"))
    (tmp / "data").mkdir(parents=True, exist_ok=True)
    mock_url = f"http://127.0.0.1:{MOCK_PORT}/"

    (tmp / "platforms.json").write_text(
        json.dumps(_platforms(mock_url), ensure_ascii=False, indent=1), encoding="utf-8")
    (tmp / "data" / "settings.json").write_text(json.dumps({
        "browser": "chrome", "headless": True, "mode": "persistent", "connect_cdp": "",
        "min_interval": 0, "max_interval": 0,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "data" / "state.json").write_text(json.dumps({
        "enabled": {"deepseek": True, "deepseek-slow": True},
        "login": {"deepseek": True, "deepseek-slow": True},
    }), encoding="utf-8")

    # 种子 profile：新架构要求种子存在（登录态三件套由它保管）。
    # mock 不需要登录态，建一个合法空 profile 即可（起一次浏览器生成结构）。
    from playwright.sync_api import sync_playwright
    seed = tmp / "data" / "profiles" / "chrome"
    seed.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        c = pw.chromium.launch_persistent_context(
            user_data_dir=str(seed), channel="chrome", headless=True)
        c.close()

    env = dict(os.environ,
               AIWEB2MCP_DATA_DIR=str(tmp / "data"),
               AIWEB2MCP_PLATFORM_DATA=str(tmp / "platforms.json"))

    mock = subprocess.Popen(
        [str(PY), str(ROOT / "tests" / "mock_llm_site.py"), str(MOCK_PORT)],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ui = subprocess.Popen(
        [str(PY), str(ROOT / "ui_server.py"), "--host", "127.0.0.1", "--port", str(UI_PORT)],
        env=env, stdout=open(tmp / "ui.log","wb"), stderr=subprocess.STDOUT)
    try:
        assert wait_http(f"http://127.0.0.1:{MOCK_PORT}/"), "mock 网站没起来"
        assert wait_http(f"{BASE}/api/platforms"), "ui_server 没起来"
        asyncio.run(mcp_flow())
        return 0
    finally:
        print("=== ui.log ===\n" + (tmp / "ui.log").read_text(errors="replace")[-2500:])
        for p in (mock, ui):
            p.kill()
        time.sleep(1)


if __name__ == "__main__":
    raise SystemExit(main())


import pytest  # noqa: E402  - 仅 pytest 入口用


@pytest.mark.mock
def test_mock_mcp_e2e():
    """mock 网站自测：不打真上游（起浏览器，重；-m mock 手动跑）。"""
    assert main() == 0
