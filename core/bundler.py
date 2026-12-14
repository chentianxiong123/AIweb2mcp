"""源码打包（内存区 + 合并 + 临时落盘 + 销毁）。

下游 agent 通过 MCP 传文件**内容**（base64），服务端在内存区暂存、合并成一个
txt、临时落盘给 Playwright（set_files 只接受真实路径）、上传后立刻销毁。

**为什么内存区**：下游传的是内容（不依赖同机路径），服务端合并时不落盘；
但 Playwright 的 `set_files`/`set_input_files` 只接受真实文件路径，所以合并后
必须**临时落盘一个 txt**（tempfile），上传完 `unlink`。最后一步躲不掉。

边界（见 docs/bundler.md）：
- 只收文本源码（语言不限，按内容合并，不做二进制判定外的过滤）
- 单文件/总量超限 → 明确抛 BundlerError（不静默截断）
- 用完销毁：临时文件 unlink + 内存区清空（finally 保证）
"""
from __future__ import annotations

import base64
import hashlib
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from core.driver import BundlerError

# 单文件上限（base64 解码后字节数）；默认 2MB（MCP 消息体积约束）
DEFAULT_MAX_FILE_MB = 2.0
# 打包总上限；默认 25MB（平台文档上传上限内：秘塔 30M）
DEFAULT_MAX_TOTAL_MB = 25.0
# 文件数量上限（平台单次上传 50 个文档，这里更保守）
DEFAULT_MAX_FILES = 50
# 安全分隔头，避免内容里出现歧义
_HEADER = "===== {name} ====="


@dataclass
class Bundler:
    """内存区：暂存下游传来的文件内容，合并成一个 txt 并临时落盘。"""

    max_file_mb: float = DEFAULT_MAX_FILE_MB
    max_total_mb: float = DEFAULT_MAX_TOTAL_MB
    max_files: int = DEFAULT_MAX_FILES
    #: 已暂存的文件（去重 by name），内存区
    _staged: dict[str, bytes] = field(default_factory=dict)
    #: 合并后临时落盘的路径（上传完销毁）
    _temp_path: Path | None = None

    def stage(self, name: str, b64: str) -> None:
        """接收下游传来的文件内容（base64 解码）到内存区。

        越界/超限/重复名 → 明确抛 BundlerError。
        """
        name = self._norm_name(name)
        if name in self._staged:
            raise BundlerError(f"重复文件: {name!r}")
        try:
            data = base64.b64decode(b64, validate=True)
        except Exception as e:
            raise BundlerError(f"文件 {name!r} base64 解码失败: {e}") from e
        self._check_size(name, len(data))
        self._staged[name] = data

    def stage_path(self, path: str, root: str = "") -> None:
        """**从本地文件读**（下游只传路径，零 token 编码）。

        path 为下游 agent 看到的**真实路径**：绝对路径直接用；相对路径按 root 解析
        （root 默认服务端 cwd）。读不到 → 明确抛 BundlerError（不静默）。
        """
        import pathlib
        p = pathlib.Path(path).expanduser()
        if not p.is_absolute():
            p = (pathlib.Path(root).expanduser() if root else pathlib.Path.cwd()) / p
        p = p.resolve()
        if not p.is_file():
            raise BundlerError(f"文件不存在: {path!r}")
        try:
            data = p.read_bytes()
        except Exception as e:
            raise BundlerError(f"读取文件失败 {path!r}: {e}") from e
        name = str(p)  # 合并头用绝对路径，下游一看就知是哪个文件
        if name in self._staged:
            raise BundlerError(f"重复文件: {path!r}")
        self._check_size(name, len(data))
        self._staged[name] = data

    @staticmethod
    def _norm_name(name: str) -> str:
        """相对路径规范化，防目录穿越（../../etc）。"""
        name = (name or "").strip()
        if not name:
            raise BundlerError("文件名不能为空")
        norm = str(Path(name)).replace("\\", "/").lstrip("/")
        if norm.startswith("..") or "/../" in norm:
            raise BundlerError(f"非法路径（目录穿越）: {name!r}")
        return norm

    def _check_size(self, name: str, size: int) -> None:
        if size > self.max_file_mb * 1024 * 1024:
            raise BundlerError(
                f"文件 {name!r} 超过单文件上限 "
                f"（{size} 字节 > {self.max_file_mb:.0f}MB）")

    def merge(self) -> str:
        """把内存区合并成一个 txt（带 `===== 路径 =====` 头）。"""
        if not self._staged:
            raise BundlerError("没有文件可打包")
        total = sum(len(d) for d in self._staged.values())
        if len(self._staged) > self.max_files:
            raise BundlerError(
                f"文件数超过上限（{len(self._staged)} > {self.max_files}）")
        if total > self.max_total_mb * 1024 * 1024:
            raise BundlerError(
                f"打包总大小超过上限（{total} 字节 > {self.max_total_mb:.0f}MB）")
        parts = []
        for name in sorted(self._staged):
            parts.append(_HEADER.format(name=name))
            parts.append(self._staged[name].decode("utf-8", errors="replace"))
        return "\n\n".join(parts)

    def write_temp(self, prefix: str = "aiweb2mcp_bundler_") -> Path:
        """合并结果临时落盘（Playwright set_files 需要真实路径）。

        返回临时文件路径；调用方用完必须调用 destroy()。
        """
        content = self.merge()
        fd, path = tempfile.mkstemp(prefix=prefix, suffix=".txt")
        with __import__("os").fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        self._temp_path = Path(path)
        return self._temp_path

    def destroy(self) -> None:
        """销毁：临时文件 unlink + 内存区清空（幂等）。"""
        if self._temp_path:
            try:
                self._temp_path.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001 - 删除失败不阻断（临时文件）
                pass
            self._temp_path = None
        self._staged.clear()

    def digest(self) -> str:
        """打包内容指纹（去重缓存/日志用）。"""
        return hashlib.sha256(self.merge().encode("utf-8")).hexdigest()[:12]


def stage_from_dicts(items: list[dict], root: str = "") -> Bundler:
    """从 MCP 参数构造并暂存。

    每个元素两种形态：
    - {"path": "/abs/a.py"}：**服务端读文件**（下游只传路径，零 token 编码）
    - {"name": "a.py", "b64": "..."}：下游传内容（跨机兜底）
    """
    b = Bundler()
    for it in items or []:
        if it.get("path"):
            b.stage_path(it["path"], root=root)
        else:
            b.stage(it.get("name", ""), it.get("b64", ""))
    return b
