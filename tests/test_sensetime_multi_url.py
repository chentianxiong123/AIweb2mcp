"""商汤多轮对话 + 来源 URL fiber 嗅探（纯 DOM 构造，不真开浏览器、不碰真实站点）。

构造一个 fake page（mock Playwright Page），其 evaluate() 返回预设的 DOM 快照
（模拟商汤多轮联网对话：每轮 user 配独立搜索面板 + reference-popover 条目把 url
挂在 React fiber props，DOM 不渲染 url）。跑 SenseTimeAdapter._read_messages，
断言：
1. 多轮不串：每轮 user 消息只配到自己那轮面板的来源（3/2 条，互不混）
2. URL 嗅探：每条来源 url 从 fiber 读回（不点击、不新开 tab）
3. 嗅探失败的条目 url 留空（不静默造数据）

**不连真实商汤、不起浏览器、不污染任何数据。**
"""
from __future__ import annotations

from unittest.mock import MagicMock

from core.archive import SenseTimeAdapter
from core.config import get_provider


def _fake_page_with_dom(raw_msgs: list[dict]) -> "MagicMock":
    """构造一个 fake page：evaluate() 直接返回预设的 DOM 解析结果（模拟 JS 跑完的输出）。

    SenseTimeAdapter._read_messages 里对 page.evaluate 的调用有两处：
      1) 主 JS（返回 raw 消息列表，含 bar + wurls）
      2) _read_websearch（返回已展开容器文本，这里没有 → 空列表）
    用 side_effect 按调用顺序返回。
    """
    import asyncio
    page = MagicMock()
    results = [raw_msgs, []]  # 主 JS → websearch 兜底
    calls = {"n": 0}

    def _evaluate(*a, **kw):
        calls["n"] += 1
        v = results[calls["n"] - 1] if calls["n"] - 1 < len(results) else []
        async def _coro():
            return v
        return _coro()

    page.evaluate = _evaluate
    return page


def _build_dom_msgs() -> list[dict]:
    """模拟商汤多轮联网对话的 DOM 解析结果（主 JS 的输出）。

    第 1 轮：乒乓球 → 3 条来源（樊振东/国乒/第三篇），前 2 条 fiber 嗅探到 url，
    第 3 条故意拿不到（模拟 fiber 链断裂）→ url 留空。
    第 2 轮：图灵奖 → 2 条来源（图灵奖揭晓/两位奠基人），都嗅探到 url。
    """
    return [
        {"role": "user", "text": "2024年巴黎奥运会乒乓球男单冠军是谁",
         "bar": "找到了 3 篇资料作为参考\n樊振东夺金\n新华网\n国乒包揽\n人民网\n第三篇（fiber 拿不到 url）\n光明日报",
         "wurls": ["https://news.cn/table1", "https://people.cn/table2", ""]},
        {"role": "assistant", "text": "冠军是樊振东", "think": ""},
        {"role": "user", "text": "2025年图灵奖颁给了谁",
         "bar": "找到了 2 篇资料作为参考\n图灵奖揭晓\n科技网\n两位奠基人\n求是",
         "wurls": ["https://sci.cn/turing1", "https://seek.cn/turing2"]},
        {"role": "assistant", "text": "图灵奖授予两人", "think": "深度思考过程"},
    ]


def test_multi_turn_each_user_pairs_own_panel() -> None:
    """多轮不串：每轮 user 消息只配到自己那轮面板的来源。"""
    ad = SenseTimeAdapter()
    page = _fake_page_with_dom(_build_dom_msgs())
    msgs = _run_read(ad, page)
    users = [m for m in msgs if m["role"] == "user"]
    assert len(users) == 2, f"应 2 轮 user，实 {len(users)}"

    u1 = next(m for m in users if "乒乓球" in m["content"])
    assert len(u1["sources"]) == 3, f"第1轮应 3 条，实 {u1['sources']}"
    assert "樊振东" in u1["sources"][0]["title"]
    assert "国乒" in u1["sources"][1]["title"]

    u2 = next(m for m in users if "图灵" in m["content"])
    assert len(u2["sources"]) == 2, f"第2轮应 2 条，实 {u2['sources']}"
    assert "图灵奖揭晓" in u2["sources"][0]["title"]

    u1_titles = {s["title"] for s in u1["sources"]}
    u2_titles = {s["title"] for s in u2["sources"]}
    assert not u1_titles & u2_titles, f"两轮来源串了: {u1_titles} ∩ {u2_titles}"


def test_url_sniffed_from_fiber() -> None:
    """URL 从 fiber 嗅探到（不点击）；拿不到的条目 url 留空。"""
    ad = SenseTimeAdapter()
    page = _fake_page_with_dom(_build_dom_msgs())
    msgs = _run_read(ad, page)
    users = [m for m in msgs if m["role"] == "user"]

    u1 = next(m for m in users if "乒乓球" in m["content"])
    u1_urls = [s["url"] for s in u1["sources"]]
    assert u1_urls[0] == "https://news.cn/table1", u1_urls
    assert u1_urls[1] == "https://people.cn/table2", u1_urls
    assert u1_urls[2] == "", f"嗅探不到的条目 url 应留空，实 {u1_urls[2]!r}"

    u2 = next(m for m in users if "图灵" in m["content"])
    u2_urls = [s["url"] for s in u2["sources"]]
    assert u2_urls == ["https://sci.cn/turing1", "https://seek.cn/turing2"], u2_urls


def test_sources_shape_has_all_keys() -> None:
    """来源形状统一：每条都有 title/source/url/snippet/date 键。"""
    ad = SenseTimeAdapter()
    page = _fake_page_with_dom(_build_dom_msgs())
    msgs = _run_read(ad, page)
    for m in msgs:
        for s in m.get("sources") or []:
            for k in ("title", "source", "url", "snippet", "date"):
                assert k in s, f"来源缺键 {k}: {s}"


def _run_read(ad: SenseTimeAdapter, page) -> list[dict]:
    """跑 _read_messages（内部 evaluate 已被 fake page 劫持成预设 DOM 快照）。"""
    import asyncio
    return asyncio.run(ad._read_messages(page))
