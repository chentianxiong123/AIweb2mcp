"""core/bundler 测试：内存区 + 合并 + 临时落盘 + 销毁。

不碰真实数据/会话，纯内存 + tempfile。覆盖：
- 合并成 txt（带 ===== 头）
- base64 解码失败 → BundlerError
- 目录穿越（../../）→ BundlerError
- 重复名 → BundlerError
- 单文件/总大小/文件数超限 → BundlerError
- 临时落盘 + 销毁（unlink + 清空）
- stage_from_dicts 从 MCP 参数构造
"""
from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest

from core.bundler import Bundler, stage_from_dicts
from core.driver import BundlerError


def _b64(s: str) -> str:
    return base64.b64encode(s.encode("utf-8")).decode("ascii")


class TestBundler:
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
        assert b.merge() == "===== a.py =====\n\n1\n\n===== b.ts =====\n\n2"

    def test_stage_from_dicts_empty(self):
        b = stage_from_dicts([])
        with pytest.raises(BundlerError):
            b.merge()

    def test_digest_stable(self):
        b1 = Bundler(); b1.stage("a.py", _b64("x"))
        b2 = Bundler(); b2.stage("a.py", _b64("x"))
        assert b1.digest() == b2.digest()


class TestStagePath:
    def test_stage_path_absolute(self, tmp_path):
        f = tmp_path / "a.py"
        f.write_text("print('from file')", encoding="utf-8")
        b = Bundler()
        b.stage_path(str(f))
        assert "print('from file')" in b.merge()
        # 合并头用绝对路径（下游一看就知）
        assert str(f) in b.merge()

    def test_stage_path_relative_with_root(self, tmp_path):
        (tmp_path / "src").mkdir()
        f = tmp_path / "src" / "b.py"
        f.write_text("x = 1", encoding="utf-8")
        b = Bundler()
        b.stage_path("src/b.py", root=str(tmp_path))
        assert "x = 1" in b.merge()

    def test_stage_path_missing_raises(self):
        b = Bundler()
        with pytest.raises(BundlerError):
            b.stage_path("/no/such/file.py")

    def test_stage_path_dup_raises(self, tmp_path):
        f = tmp_path / "a.py"
        f.write_text("1", encoding="utf-8")
        b = Bundler()
        b.stage_path(str(f))
        with pytest.raises(BundlerError):
            b.stage_path(str(f))

    def test_stage_from_dicts_path(self, tmp_path):
        f = tmp_path / "c.py"
        f.write_text("y = 2", encoding="utf-8")
        b = stage_from_dicts([{"path": str(f)}])
        assert "y = 2" in b.merge()

    def test_stage_from_dicts_mixed(self, tmp_path):
        f = tmp_path / "d.py"
        f.write_text("z = 3", encoding="utf-8")
        b = stage_from_dicts([
            {"path": str(f)},
            {"name": "e.ts", "b64": _b64("const e = 4;")},
        ])
        m = b.merge()
        assert "z = 3" in m
        assert "const e = 4;" in m
