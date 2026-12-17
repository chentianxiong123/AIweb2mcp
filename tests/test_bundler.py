"""core/bundler 测试：内存区 + 直传改名 + 合并回退 + 销毁。

不碰真实数据/会话，纯内存 + tempfile。覆盖：
- 直传 payloads：路径编码 + 原名追加 .txt、BOM、二进制不动、编码碰撞报错
- 合并成 txt（带 ===== 头，回退路径）
- base64 解码失败 → BundlerError
- 目录穿越（../../）→ BundlerError
- 重复名 → BundlerError
- 单文件/总大小/文件数超限 → BundlerError
- 临时落盘 + 销毁（unlink + 清空）
- stage_from_dicts 从 MCP 参数构造
"""
from __future__ import annotations

import base64
from pathlib import Path

import pytest

from core.bundler import Bundler, stage_from_dicts
from core.driver import BundlerError


def _b64(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


class TestBundler:
    # ---- 直传 payloads（主路径） ----

    def test_payloads_rename_and_bom(self):
        b = stage_from_dicts([
            {"name": "core/login.py", "b64": _b64("print('登录')")},
            {"name": "web/index.ts", "b64": _b64("const x = 1;")},
        ])
        ps = b.payloads()
        names = [p["name"] for p in ps]
        # 路径编码 + 原后缀保留 + 追加 .txt（商汤 accept 放行，语言信息不丢）
        assert names == ["core__login.py.txt", "web__index.ts.txt"]
        assert all(p["mimeType"] == "text/plain" for p in ps)
        # 中文文本加 BOM（防商汤解析乱码），内容可解码回原文
        assert ps[0]["buffer"].startswith(b"\xef\xbb\xbf")
        assert "登录".encode() in ps[0]["buffer"]

    def test_payloads_same_basename_different_dirs_no_collision(self):
        b = stage_from_dicts([
            {"name": "a/utils.py", "b64": _b64("A_MARK")},
            {"name": "b/utils.py", "b64": _b64("B_MARK")},
        ])
        names = [p["name"] for p in b.payloads()]
        assert names == ["a__utils.py.txt", "b__utils.py.txt"]

    def test_payloads_binary_no_bom(self):
        raw = b"\xff\xfe\x00binary"
        b = Bundler()
        b.stage("data.bin", base64.b64encode(raw).decode("ascii"))
        ps = b.payloads()
        assert ps[0]["buffer"] == raw  # 非 utf-8 不加 BOM、不改内容

    def test_payloads_empty_raises(self):
        with pytest.raises(BundlerError):
            Bundler().payloads()

    def test_upload_name_encoding(self):
        from core.bundler import upload_name

        assert upload_name("a/b/c.py") == "a__b__c.py.txt"
        assert upload_name("x.txt") == "x.txt.txt"  # 已是 txt 也追加，后缀不替换

    # ---- 合并回退（merge 保留） ----

    def test_merge_produces_txt_with_headers(self):
        b = Bundler()
        b.stage("src/a.py", _b64("print('a')"))
        b.stage("src/b.ts", _b64("const b = 1;"))
        merged = b.merge()
        assert "===== src/a.py =====" in merged
        assert "===== src/b.ts =====" in merged
        assert "print('a')" in merged
        assert "const b = 1;" in merged
        # 头在内容前（有序）
        assert merged.index("===== src/a.py =====") < merged.index("print('a')")

    def test_merge_empty_raises(self):
        b = Bundler()
        with pytest.raises(BundlerError):
            b.merge()

    def test_bad_base64_raises(self):
        b = Bundler()
        with pytest.raises(BundlerError):
            b.stage("a.py", "not-valid-base64!!!")

    def test_empty_name_raises(self):
        b = Bundler()
        with pytest.raises(BundlerError):
            b.stage("", _b64("x"))

    def test_dir_traversal_raises(self):
        b = Bundler()
        with pytest.raises(BundlerError):
            b.stage("../../etc/passwd", _b64("x"))

    def test_dup_name_raises(self):
        b = Bundler()
        b.stage("a.py", _b64("1"))
        with pytest.raises(BundlerError):
            b.stage("a.py", _b64("2"))

    def test_single_file_limit(self):
        b = Bundler(max_file_mb=0.00001)  # ~10 字节
        with pytest.raises(BundlerError):
            b.stage("big.py", _b64("x" * 100))

    def test_total_limit(self):
        b = Bundler(max_total_mb=0.0000001)  # ~0.1 字节，1 字节内容必超
        b.stage("a.py", _b64("x"))
        with pytest.raises(BundlerError):
            b.merge()

    def test_file_count_limit(self):
        b = Bundler(max_files=1)
        b.stage("a.py", _b64("1"))
        b.stage("b.py", _b64("2"))
        with pytest.raises(BundlerError):
            b.merge()

    def test_write_temp_and_destroy(self):
        b = Bundler()
        b.stage("a.py", _b64("hello"))
        p = b.write_temp()
        assert Path(p).exists()
        assert Path(p).read_text("utf-8") == b.merge()
        b.destroy()
        assert not Path(p).exists()  # unlink 成功
        assert b._staged == {}  # 内存区清空

    def test_destroy_idempotent(self):
        b = Bundler()
        b.stage("a.py", _b64("1"))
        p = b.write_temp()
        b.destroy()
        b.destroy()  # 再调不炸
        assert not Path(p).exists()

    def test_stage_from_dicts(self):
        b = stage_from_dicts([
            {"name": "a.py", "b64": _b64("1")},
            {"name": "b.ts", "b64": _b64("2")},
        ])
        assert "a.py" in b._staged
        assert "b.ts" in b._staged
        assert b.merge() == "\ufeff===== a.py =====\n\n1\n\n===== b.ts =====\n\n2"

    def test_stage_from_dicts_empty(self):
        b = stage_from_dicts([])
        with pytest.raises(BundlerError):
            b.merge()

    def test_digest_stable(self):
        b1 = Bundler()
        b1.stage("a.py", _b64("x"))
        b2 = Bundler()
        b2.stage("a.py", _b64("x"))
        assert b1.digest() == b2.digest()


