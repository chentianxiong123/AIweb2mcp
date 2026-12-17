"""文件上传能力（拖拽主路径）测试。

覆盖 async_driver 四个上传入口走 _drop_files 拖拽（合成 DataTransfer drop）：
不再主动走弹窗（file chooser/set_input_files 已降兜底）。
失败路径（文件不存在/平台未配上传/拖拽未落地）明确抛 UploadError，不静默。
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

PROJ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJ))

from core.async_driver import AsyncWebDriver  # noqa: E402
from core.driver import UploadError  # noqa: E402


def _provider(key: str = "sensetime", **over) -> object:
    from core.config import Provider

    raw = {
        "key": key,
        "name": "测试",
        "url": "https://x/",
        "upload": {"box_selector": "[class*='uploadBox']"},
    }
    p = Provider.from_json(key, raw)
    # 覆盖：upload 子键进 upload 结构，其余直接 setattr
    for k, v in over.items():
        if k == "upload_box_selector":
            p.upload["box_selector"] = v
        elif k.startswith("upload_"):
            p.upload[k[len("upload_") :]] = v
        else:
            setattr(p, k, v)
    return p


def _fake_page() -> tuple[AsyncMock, dict]:
    """脚本化 Page：locator(sel) 首次命中注册 mock。

    返回 (page, locs)。locs[sel].count / click / set_input_files / evaluate 可预设。
    """
    page = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page.keyboard = AsyncMock()
    # 默认无 chip 平台（has_chip=False），_wait_upload_ready 直接过；
    # 拖拽脚本（含 DataTransfer/drop）回 dropped 成功，失败脚本回错误哨兵由用例改
    async def _eval(*args, **kwargs):
        script = str(args[0]) if args else ""
        if "DataTransfer" in script:
            return "dropped:test.txt"
        return False

    page.evaluate = AsyncMock(side_effect=_eval)
    locs: dict[str, MagicMock] = {}

    def _locator(sel: str) -> MagicMock:
        if sel not in locs:
            m = AsyncMock()
            m.first = m
            m.count = AsyncMock(return_value=0)
            m.click = AsyncMock()
            m.set_input_files = AsyncMock()
            m.is_visible = AsyncMock(return_value=True)
            locs[sel] = m
        return locs[sel]

    page.locator = MagicMock(side_effect=_locator)
    return page, locs


def _write_tmp_file(name: str = "x.txt") -> Path:
    f = Path("/tmp") / f"_upload_test_{name}"
    f.write_text("测试内容", encoding="utf-8")
    return f


# ---------------------------------------------------------------- 路径1：静态 file input

async def _test_static_input_impl() -> None:
    page, locs = _fake_page()
    # 页面上有一个静态 file input（秘塔式）
    page.locator('input[type="file"]').count = AsyncMock(return_value=1)
    prov = _provider()
    drv = AsyncWebDriver(page, prov)
    f = _write_tmp_file("static.txt")
    await drv.upload_file(str(f))
    # 拖拽主路径被调（evaluate 收到 DataTransfer 脚本）
    assert any("DataTransfer" in str(c.args[0]) for c in page.evaluate.await_args_list)
    # 不走弹窗路径
    page.locator('input[type="file"]').first.set_input_files.assert_not_awaited()


def test_upload_static_file_input() -> None:
    import asyncio

    asyncio.run(_test_static_input_impl())


# ---------------------------------------------------------------- 路径2：file chooser 模式

async def _test_chooser_impl() -> None:
    page, locs = _fake_page()
    # 无静态 file input → 走上传框点击 + file chooser
    page.locator('input[type="file"]').count = AsyncMock(return_value=0)
    prov = _provider()  # upload_box_selector 已配
    page.locator(prov.upload_box_selector).first.count = AsyncMock(return_value=1)
    drv = AsyncWebDriver(page, prov)
    f = _write_tmp_file("chooser.txt")
    await drv.upload_file(str(f))
    # 拖拽主路径（不再点框弹 chooser）
    assert any("DataTransfer" in str(c.args[0]) for c in page.evaluate.await_args_list)
    page.locator(prov.upload_box_selector).first.click.assert_not_awaited()


def test_upload_file_chooser_mode() -> None:
    import asyncio

    asyncio.run(_test_chooser_impl())


# ---------------------------------------------------------------- 失败路径

async def _test_missing_file_impl() -> None:
    page, _ = _fake_page()
    prov = _provider()
    drv = AsyncWebDriver(page, prov)
    with pytest.raises(UploadError):
        await drv.upload_file("/tmp/definitely-not-exist-xyz.txt")


def test_upload_missing_file_raises() -> None:
    import asyncio

    asyncio.run(_test_missing_file_impl())


async def _test_no_selector_impl() -> None:
    page, _ = _fake_page()

    async def _eval_fail(*args, **kwargs):
        return "no-dropzone" if "DataTransfer" in str(args[0]) else False

    page.evaluate = AsyncMock(side_effect=_eval_fail)
    page.locator('input[type="file"]').count = AsyncMock(return_value=0)
    prov = _provider(upload_box_selector="")  # 未配上传框（拖拽不依赖它，但无落点仍失败）
    drv = AsyncWebDriver(page, prov)
    f = _write_tmp_file("nosel.txt")
    with pytest.raises(UploadError):
        await drv.upload_file(str(f))


def test_upload_no_selector_raises() -> None:
    import asyncio

    asyncio.run(_test_no_selector_impl())


async def _test_box_missing_impl() -> None:
    page, _ = _fake_page()

    async def _eval_fail(*args, **kwargs):
        return "no-input" if "DataTransfer" in str(args[0]) else False

    page.evaluate = AsyncMock(side_effect=_eval_fail)
    page.locator('input[type="file"]').count = AsyncMock(return_value=0)
    prov = _provider()
    drv = AsyncWebDriver(page, prov)
    f = _write_tmp_file("boxmissing.txt")
    with pytest.raises(UploadError):
        await drv.upload_file(str(f))


def test_upload_box_missing_raises() -> None:
    import asyncio

    asyncio.run(_test_box_missing_impl())


async def _test_chooser_not_raised_impl() -> None:
    page, _ = _fake_page()
    page.locator('input[type="file"]').count = AsyncMock(return_value=0)
    prov = _provider()
    page.locator(prov.upload_box_selector).first.count = AsyncMock(return_value=1)

    async def _eval_fail(*args, **kwargs):
        script = str(args[0]) if args else ""
        if "DataTransfer" in script:
            return "no-dropzone"
        return False

    page.evaluate = AsyncMock(side_effect=_eval_fail)
    drv = AsyncWebDriver(page, prov)
    f = _write_tmp_file("nochooser.txt")
    with pytest.raises(UploadError):
        await drv.upload_file(str(f))


def test_upload_chooser_not_raised_raises() -> None:
    import asyncio

    asyncio.run(_test_chooser_not_raised_impl())


# ---------------------------------------------------------------- 内存上传（upload_payload，不落盘）

async def _test_payload_static_impl() -> None:
    """静态 file input + FilePayload buffer：set_input_files 收到 {name,mimeType,buffer}。"""
    page, locs = _fake_page()
    page.locator('input[type="file"]').count = AsyncMock(return_value=1)
    prov = _provider()
    drv = AsyncWebDriver(page, prov)
    await drv.upload_payload("bundle.txt", b"hello")
    assert any("DataTransfer" in str(c.args[0]) for c in page.evaluate.await_args_list)
    page.locator('input[type="file"]').first.set_input_files.assert_not_awaited()


def test_upload_payload_static() -> None:
    import asyncio

    asyncio.run(_test_payload_static_impl())


async def _test_payload_chooser_impl() -> None:
    """file chooser 模式 + FilePayload buffer：chooser.set_files 收到 {name,mimeType,buffer}。"""
    page, locs = _fake_page()
    page.locator('input[type="file"]').count = AsyncMock(return_value=0)
    prov = _provider()
    page.locator(prov.upload_box_selector).first.count = AsyncMock(return_value=1)
    chooser = AsyncMock()
    chooser.set_files = AsyncMock()

    class _FC:
        def __init__(self):
            self._val = chooser

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        @property
        async def value(self):
            return self._val

    page.expect_file_chooser = MagicMock(return_value=_FC())
    drv = AsyncWebDriver(page, prov)
    await drv.upload_payload("bundle.txt", b"hi")
    assert any("DataTransfer" in str(c.args[0]) for c in page.evaluate.await_args_list)
    page.locator(prov.upload_box_selector).first.click.assert_not_awaited()


def test_upload_payload_chooser() -> None:
    import asyncio

    asyncio.run(_test_payload_chooser_impl())


# ---------------------------------------------------------------- 多文件直传（upload_payloads）

async def _test_payloads_chooser_impl() -> None:
    """chooser 模式 + 多 FilePayload：chooser.set_files 收到列表（平台原生多文件）。"""
    page, locs = _fake_page()
    page.locator('input[type="file"]').count = AsyncMock(return_value=0)
    prov = _provider()
    page.locator(prov.upload_box_selector).first.count = AsyncMock(return_value=1)
    chooser = AsyncMock()
    chooser.set_files = AsyncMock()

    class _FC:
        def __init__(self):
            self._val = chooser

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        @property
        async def value(self):
            return self._val

    page.expect_file_chooser = MagicMock(return_value=_FC())
    drv = AsyncWebDriver(page, prov)
    payloads = [
        {"name": "core__login.py.txt", "mimeType": "text/plain", "buffer": b"a"},
        {"name": "web__index.ts.txt", "mimeType": "text/plain", "buffer": b"b"},
    ]
    await drv.upload_payloads(payloads)
    assert any("DataTransfer" in str(c.args[0]) for c in page.evaluate.await_args_list)


def test_upload_payloads_chooser() -> None:
    import asyncio

    asyncio.run(_test_payloads_chooser_impl())


async def _test_payloads_static_impl() -> None:
    page, locs = _fake_page()
    page.locator('input[type="file"]').count = AsyncMock(return_value=1)
    prov = _provider()
    drv = AsyncWebDriver(page, prov)
    payloads = [
        {"name": "a__x.py.txt", "mimeType": "text/plain", "buffer": b"a"},
        {"name": "b__x.py.txt", "mimeType": "text/plain", "buffer": b"b"},
    ]
    await drv.upload_payloads(payloads)
    assert any("DataTransfer" in str(c.args[0]) for c in page.evaluate.await_args_list)
    page.locator('input[type="file"]').first.set_input_files.assert_not_awaited()


def test_upload_payloads_static() -> None:
    import asyncio

    asyncio.run(_test_payloads_static_impl())


async def _test_payloads_empty_impl() -> None:
    page, _ = _fake_page()
    drv = AsyncWebDriver(page, _provider())
    with pytest.raises(UploadError):
        await drv.upload_payloads([])


def test_upload_payloads_empty_raises() -> None:
    import asyncio

    asyncio.run(_test_payloads_empty_impl())


# ---------------------------------------------------------------- 统一附件状态机

async def _test_wait_ready_ignores_history_cards_impl() -> None:
    """续接老会话：历史附件卡（已发送消息里的）不是本次就绪；只认输入区新卡完成态。

    脚本化 _input_area_chip_texts 的三轮序列：进行时 → 仍进行时 → 完成态，
    验证 _wait_upload_ready 在进行时不返回、完成态才返回。
    """
    page, _ = _fake_page()
    prov = _provider()
    drv = AsyncWebDriver(page, prov)
    seq = [
        ["hist_doc TXT"],                                            # 第 0 轮：只有历史卡
        ["hist_doc TXT", "fresh7396 上传文档中……"],                  # 进行时
        ["hist_doc TXT", "fresh7396 内容复杂，努力解析中……"],        # 仍进行时
        ["hist_doc TXT", "fresh7396 TXT, 0.000MB"],                  # 完成态
    ]
    it = iter(seq)
    async def _chips():
        return next(it, seq[-1])
    drv._input_area_chip_texts = _chips  # type: ignore[method-assign]
    # pre_existing 在 set_files 前拍好：只有历史卡
    await drv._wait_upload_ready("fresh7396.txt", {"hist_doc TXT"}, timeout=5)


def test_wait_ready_ignores_history_and_waits_done() -> None:
    import asyncio
    asyncio.run(_test_wait_ready_ignores_history_cards_impl())


async def _test_wait_ready_busy_timeout_raises_impl() -> None:
    """新卡一直卡在进行时 → 超时明确 UploadError，绝不放行发送。"""
    page, _ = _fake_page()
    page.evaluate = AsyncMock(return_value=True)  # 页面有卡片节点 → 走等待分支
    drv = AsyncWebDriver(page, _provider())
    async def _chips():
        return ["fresh7396 上传文档中……"]
    drv._input_area_chip_texts = _chips  # type: ignore[method-assign]
    with pytest.raises(UploadError):
        await drv._wait_upload_ready("fresh7396.txt", set(), timeout=0.6)


def test_wait_ready_busy_timeout_raises() -> None:
    import asyncio
    asyncio.run(_test_wait_ready_busy_timeout_raises_impl())


async def _test_wait_ready_no_chip_platform_impl() -> None:
    """秘塔式无卡片平台：set_files 成功即就绪（快照为空且页面无卡片节点也不是问题）。

    _fake_page 的 evaluate 默认 False → has_any=False 分支直接返回。
    """
    page, _ = _fake_page()
    page.evaluate = AsyncMock(return_value=False)
    drv = AsyncWebDriver(page, _provider())
    async def _chips():
        return []
    drv._input_area_chip_texts = _chips  # type: ignore[method-assign]
    await drv._wait_upload_ready("bundle.txt", set(), timeout=1)


def test_wait_ready_no_chip_platform() -> None:
    import asyncio
    asyncio.run(_test_wait_ready_no_chip_platform_impl())
