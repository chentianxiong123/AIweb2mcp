"""usage 记账对两种 thinking 形状都成功（不崩、不漏账）。

背景：商汤 DOM 归档的 assistant 消息 thinking 是 [""]（str 占位），
秘塔 API 归档是 [{type, text, ...}]（dict）。record_usage 必须两者都吃。
"""

from __future__ import annotations

import json
from pathlib import Path

import core.archive as CA


def _record_usage_to_tmp(tmp_path: Path, platform: str, record: dict) -> dict:
    f = tmp_path / "usage.json"
    CA.USAGE_FILE = f
    CA.record_usage(platform, record)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def test_usage_sensetime_str_thinking(tmp_path: Path) -> None:
    """商汤结构：thinking 是 [\"\"] 占位空串（str）→ 不崩，空串 0 token。"""
    rec = {"messages": [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "世界", "thinking": ["", ""], "sources": [], "ts": None},
    ]}
    u = _record_usage_to_tmp(tmp_path, "sensetime", rec)
    assert u["tokens_in"] == 2, u
    assert u["tokens_out"] == 2, u  # 正文 世界=2，空串 thinking=0
    assert u["message_count"] == 2
    assert u["by_platform"]["sensetime"]["tokens_out"] == 2


def test_usage_metaso_dict_thinking(tmp_path: Path) -> None:
    """秘塔结构：thinking 是 dict（{type, text}）→ 思考区文本计入 out。"""
    rec = {"messages": [
        {"role": "user", "content": "你好"},
        {"role": "assistant", "content": "世界",
         "thinking": [{"type": "search", "text": "思考甲"},
                      {"type": "text", "text": "世界"}], "sources": [], "ts": None},
    ]}
    u = _record_usage_to_tmp(tmp_path, "metaso", rec)
    assert u["tokens_out"] == 2 + 3 + 2, u  # 正文2 + 思考3 + text段2
    assert u["by_platform"]["metaso"]["tokens_in"] == 2


def test_usage_no_thinking_field(tmp_path: Path) -> None:
    """无 thinking 字段的消息 → 正常只算正文。"""
    rec = {"messages": [
        {"role": "user", "content": "abcd"},
        {"role": "assistant", "content": "ef"},
    ]}
    u = _record_usage_to_tmp(tmp_path, "zz", rec)
    assert u["tokens_in"] == 2 and u["tokens_out"] == 1, u


def test_usage_empty_messages_noop(tmp_path: Path) -> None:
    """空消息列表 → 不写 usage（不造假账）。"""
    u = _record_usage_to_tmp(tmp_path, "zz", {"messages": []})
    assert u == {}, u
