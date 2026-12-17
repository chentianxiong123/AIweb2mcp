"""单元测试：核心纯逻辑（不依赖浏览器/网络/登录，可 CI 跑）。"""

import re
import tempfile
import os

import pytest

from core.config import load_providers, get_browser, get_provider
from core.async_driver import AsyncWebDriver


def test_enabled_switch(tmp_path, monkeypatch):
    """供应商启停：set_enabled 持久化 + list_llms 返回 enabled（默认开）。"""
    from core import ask

    from core import state_store
    monkeypatch.setattr(state_store, "STATE_FILE", tmp_path / "state.json")
    r = ask.set_enabled("deepseek", False)
    assert r == {"platform": "deepseek", "enabled": False}
    llms = {x["key"]: x for x in ask.list_llms()}
    assert llms["deepseek"]["enabled"] is False
    assert llms["doubao"]["enabled"] is True  # 默认全开
    ask.set_enabled("deepseek", True)
    llms = {x["key"]: x for x in ask.list_llms()}
    assert llms["deepseek"]["enabled"] is True


def test_enabled_map_and_login(tmp_path, monkeypatch):
    """_enabled_map：启停开关(默认开) 且 已登录 才参与轮换。"""
    from core import ask

    from core import state_store
    monkeypatch.setattr(state_store, "STATE_FILE", tmp_path / "state.json")
    # 未登录 → 全 False（login 为空）
    m = ask._enabled_map()
    assert all(v is False for v in m.values())
    # 登录 deepseek + 关 doubao
    s = ask._state()
    s["login"] = {"deepseek": True, "doubao": True}
    s["enabled"] = {"doubao": False}
    ask._save(s)
    m = ask._enabled_map()
    assert m["deepseek"] is True
    assert m["doubao"] is False  # 启停关 → 不参与
    assert m["kimi"] is False  # 未登录 → 不参与
from core.lock import ProfileLock


def test_load_providers():
    ps = load_providers()
    assert len(ps) == 10
    assert set(ps) == {"doubao", "deepseek", "kimi", "qwen", "qwen_intl", "zhipu", "yuanbao",
                       "metaso", "sensetime", "wenxin"}
    for key, p in ps.items():
        assert p.url.startswith("http"), f"{key} url"
        assert p.name, f"{key} name"
    # Jimmy 是纯测试靶场（tests/jimmy_target.json）：不在生产面、不进管理台/MCP
    import json as _json
    from pathlib import Path as _P

    from core.config import Provider as _Provider

    _j = _json.loads((_P(__file__).parent / "jimmy_target.json").read_text(encoding="utf-8"))["jimmy"]
    _p = _Provider.from_json("jimmy", _j)
    assert _p.validate(session_by_url=True) == []
    assert "jimmy" not in ps


def test_provider_contract_validate():
    """归一化契约（docs/platform-contract.md）：合规为空、缺必填报警、会话分型。"""
    from core.config import Provider

    ok = Provider(key="t", name="T", url="https://x/", input_selector="textarea",
                  message_list_selector="[class*=msg]", user_message_selector="[class*=q]",
                  logged_out_selector="text=登录", last_message_only=True,
                  conversation_id_pattern=r"/chat/(\d+)", conversation_url_fmt="{base}/chat/{id}",
                  generating_selector="[class*=loading]")
    assert ok.validate(session_by_url=True) == []
    # 缺 observer 发送确认选择器 → 必报（秘塔事故规则）
    bad = Provider(key="t", name="T", url="https://x/", input_selector="textarea",
                   message_list_selector="[class*=msg]", logged_out_selector="text=登录",
                   last_message_only=True,
                   conversation_id_pattern=r"/chat/(\d+)", conversation_url_fmt="{base}/chat/{id}",
                   generating_selector="[class*=loading]")
    assert any("user_message_selector" in e for e in bad.validate())
    # 标题型会话跳过 URL 两项
    assert ok.validate(session_by_url=False) == []
    # 登录双空必报
    no_login = Provider(key="t", name="T", url="https://x/", input_selector="textarea",
                        message_list_selector="[class*=msg]", user_message_selector="[class*=q]",
                        last_message_only=True,
                        generating_selector="[class*=loading]")
    assert any("登录" in e for e in no_login.validate(session_by_url=False))


def test_provider_fields():
    ps = load_providers()
    assert ps["deepseek"].input_selector == "textarea"
    assert ps["doubao"].input_selector == '[contenteditable="true"]'
    assert ps["deepseek"].conversation_id_pattern
    # metaso：2026-12-16 简化后只留 简洁/深入（深度研究已废）
    assert ps["metaso"].models["list"] == ["简洁", "深入"]
    assert ps["metaso"].models["maintained"] == ["简洁", "深入"]
    # 思考/回答/会话模式类平台不再维护档位（kimi/yuanbao/wenxin）
    for pid in ("kimi", "yuanbao", "wenxin"):
        assert not ps[pid].models, (pid, ps[pid].models)


def test_provider_has_no_dead_fields():
    """Provider 只保留代码真正读取的字段（声明了没人用 = 死代码）。"""
    p = load_providers()["doubao"]
    for dead in ("verified", "send_enter", "supports_image", "genimage_prefix",
                 "image_referer", "image_id_pattern", "extra"):
        assert not hasattr(p, dead), f"{dead} 是死字段，应删"


def test_only_real_models_and_switches_maintained():
    """2026-12-16 简化裁决：只维护真模型 + 真开关（防假档位回流）。

    - models 只在 6 家声明（doubao/qwen/qwen_intl/zhipu/sensetime/metaso）
    - kimi/yuanbao/wenxin 的思考/回答/会话模式 → 不维护（用平台默认）
    - options 只在 deepseek/sensetime（全 toggle）
    - metaso 搜索范围维度已废除（页面已无该控件）
    - 平台没提供的档位不进 list（metaso 深度研究 / sensetime Video-Beta）
    """
    ps = load_providers()
    with_models = {k for k, p in ps.items() if p.models and p.models.get("list")}
    assert with_models == {"doubao", "qwen", "qwen_intl", "zhipu", "sensetime", "metaso"}, with_models
    with_options = {k for k, p in ps.items() if p.options}
    assert with_options == {"deepseek", "sensetime"}, with_options
    assert set(ps["deepseek"].options) == {"深度思考", "联网搜索"}
    assert set(ps["sensetime"].options) == {"深度思考", "联网"}
    for p in ps.values():
        for cfg in (p.options or {}).values():
            assert cfg.get("type") == "toggle", (p.key, cfg)
    assert ps["metaso"].models["list"] == ["简洁", "深入"]
    assert ps["sensetime"].models["list"] == ["SenseNova-V6.5-Pro"]
    assert "极致" not in ps["zhipu"].models["list"]


def test_get_provider_unknown():
    with pytest.raises(KeyError):
        get_provider("nope")


def test_browser_setting_default():
    assert get_browser() in ("chrome", "msedge", "chromium")


def test_conversation_url():
    p = load_providers()["deepseek"]
    u = p.conversation_url_fmt.format(base=p.url.rstrip("/"), id="abc-123")
    assert u.endswith("/abc-123")


def test_selector_candidates():
    """selector 候选归一化：单串/数组/分号串/空/去重。"""
    from core.config import selector_candidates

    assert selector_candidates("[contenteditable=\"true\"]") == ["[contenteditable=\"true\"]"]
    assert selector_candidates(["a", "b"]) == ["a", "b"]
    assert selector_candidates("a; b ; c") == ["a", "b", "c"]
    assert selector_candidates("") == []
    assert selector_candidates(None) == []
    assert selector_candidates(["x", "x", "y"]) == ["x", "y"]  # 去重保序


@pytest.mark.parametrize(
    "key,url,expect",
    [
        ("deepseek", "https://chat.deepseek.com/a/chat/s/abc-123", "abc-123"),
        ("doubao", "https://www.doubao.com/chat/12345", "12345"),
        ("kimi", "https://www.kimi.com/chat/abc-def", "abc-def"),
    ],
)
def test_cid_regex(key, url, expect):
    p = load_providers()[key]
    m = re.search(p.conversation_id_pattern, url)
    assert m, f"{key} 正则未匹配 {url}"
    assert m.group(1) == expect


def test_extract_answer():
    d = AsyncWebDriver(None, load_providers()["doubao"])
    ans = d._extract_answer("帮我看看天气 今天晴朗 适合出行", "帮我看看天气")
    assert ans == "今天晴朗 适合出行"


def test_extract_answer_missing_prompt():
    """提问已被清出列表时，返回整段文本。"""
    d = AsyncWebDriver(None, load_providers()["doubao"])
    assert d._extract_answer("只有回答", "不存在的提问") == "只有回答"


def test_normalize():
    d = AsyncWebDriver(None, load_providers()["doubao"])
    assert d._normalize("a  b\nc") == "a b c"


def test_profile_lock():
    fd, path = tempfile.mkstemp()
    os.close(fd)
    l1 = ProfileLock(path, timeout=1.0)
    l1.acquire()
    l2 = ProfileLock(path, timeout=0.5)
    with pytest.raises(TimeoutError):
        l2.acquire()  # 被 l1 占用，超时
    l1.release()
    l2.acquire()  # l1 释放后可获取
    l2.release()
    os.unlink(path)


def test_mode_default():
    from core.config import set_cdp_url, get_mode, set_mode

    set_mode("persistent")
    set_cdp_url("")
    assert get_mode() == "persistent"


def test_mode_invalid():
    from core.config import set_mode

    with pytest.raises(ValueError):
        set_mode("bogus")


def test_interval_roundtrip():
    from core.config import get_interval, set_interval

    set_interval(3.0, 7.0)
    lo, hi = get_interval()
    assert (lo, hi) == (3.0, 7.0)


def test_interval_swapped():
    from core.config import get_interval, set_interval

    set_interval(9.0, 2.0)  # hi<lo 自动交换
    lo, hi = get_interval()
    assert lo <= hi
