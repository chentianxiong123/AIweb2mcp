"""profile_cleanup 的单元测试（纯临时目录，不碰真实 data/）。

覆盖：
- collect() 只出白名单项，保护目录永不入列
- clean_cache 干跑 = 只报告不删；apply = 删白名单、跳过保护名单
- chrome_using_profile 在无 Chrome 时返回空
- maybe_clean 阈值：小 profile 不清，大 profile 才清
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import profile_cleanup as pc


def _mk_profile(root: Path, *, cache: int = 1, cookies: int = 1, indexed: int = 1) -> Path:
    """搭一个假 profile：Default/Cache、Default/Code Cache、Cookies、IndexedDB。"""
    prof = root / "chrome"
    (prof / "Default" / "Cache").mkdir(parents=True, exist_ok=True)
    (prof / "Default" / "Code Cache").mkdir(parents=True, exist_ok=True)
    (prof / "Default" / "IndexedDB").mkdir(parents=True, exist_ok=True)
    (prof / "optimization_guide_model_store").mkdir(parents=True, exist_ok=True)
    for d in ("Default/Cache", "Default/Code Cache", "optimization_guide_model_store"):
        for i in range(cache):
            (prof / d / f"f{i}.bin").write_bytes(b"x" * 1024)
    for d in ("Default/IndexedDB",):
        for i in range(indexed):
            (prof / d / f"i{i}.bin").write_bytes(b"y" * 1024)
    (prof / "Default" / "Cookies").write_bytes(b"COOKIE" * 100)
    return prof


def test_collect_only_whitelist(tmp_path: Path) -> None:
    prof = _mk_profile(tmp_path)
    items = pc.collect(prof)
    paths = {str(p.relative_to(prof)) for p, _k in items}
    # mock 里真实存在的白名单项（Cache/Code Cache/optimization）应全部入列
    for rel in ("Cache", "Code Cache"):
        assert f"Default/{rel}" in paths
    assert "optimization_guide_model_store" in paths
    # 保护名单项绝不入列
    for rel in ("Default/Cookies", "Default/IndexedDB", "Default/Local Storage"):
        assert rel not in paths, f"{rel} 不该进清理清单"


def test_clean_cache_dry_run_no_delete(tmp_path: Path) -> None:
    prof = _mk_profile(tmp_path)
    before = pc.dir_size(prof)
    rep = pc.clean_cache(prof, apply=False)
    assert rep["freed"] == before - rep["after"]  # 干跑 after = 预估值
    assert pc.dir_size(prof) == before  # 干跑不删任何东西


def test_clean_cache_apply_deletes_cache_not_cookies(tmp_path: Path) -> None:
    prof = _mk_profile(tmp_path)
    cookies = prof / "Default" / "Cookies"
    cookies_before = cookies.read_bytes()
    rep = pc.clean_cache(prof, apply=True)
    assert rep["freed"] > 0
    assert any(d["deleted"] for d in rep["items"])
    assert not (prof / "Default" / "Cache").exists()  # 缓存已删
    assert cookies.read_bytes() == cookies_before  # 登录态字节级未变
    assert (prof / "Default" / "IndexedDB").exists()  # IndexedDB 未动
    assert (prof / "Default" / "Cookies").exists()


def test_maybe_clean_threshold(tmp_path: Path) -> None:
    prof = _mk_profile(tmp_path, cache=1)
    # 阈值很大（远大于 profile 体积）→ 不清
    assert pc.maybe_clean(prof, threshold_mb=10_000) is None
    # 阈值 0 → 永远清（dir_size 一定 >= 0）
    rep = pc.maybe_clean(prof, threshold_mb=0)
    assert rep is not None and rep["freed"] > 0


def test_chrome_using_profile_no_chrome(tmp_path: Path) -> None:
    prof = _mk_profile(tmp_path)
    assert pc.chrome_using_profile(prof) == []
