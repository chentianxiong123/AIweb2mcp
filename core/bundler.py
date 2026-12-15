"""多文件直传暂存：校验 + 改名（原名追加 .txt）为平台白名单可吞的名字。

下游 agent 通过 MCP 传文件**内容**（base64），服务端在内存区暂存、逐个校验后
构造 Playwright FilePayload 列表，平台以原生多文件上传接收（不合并）。

**为什么不合并**：平台文档口一般 multiple=True 且按后缀放行（商汤 accept 含
.txt）；代码文件进不了白名单只是后缀问题，内容本就是纯文本——原名追加 `.txt`
（`login.py` → `login.py.txt`）即可直传，平台逐个解析，正文保真待真机验收。
路径信息靠编码进文件名保留：`core/login.py` → `core__login.py.txt`。

**为什么内存区**：下游传的是内容（不依赖同机路径），服务端只收内容不落盘；
Playwright 原生接受 FilePayload `{name, mimeType, buffer}`，无需临时文件。

边界（见 docs/bundler.md）：
- 只收文本源码（语言不限，按内容转交，不做二进制判定外的过滤）
- 单文件/总量/数量超限 → 明确抛 BundlerError（不静默截断）
- 用完销毁：内存区清空（finally 保证）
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
# utf-8 BOM：商汤解析器按错误编码猜测导致中文乱码（实测），BOM 是明确的
# utf-8 信号。只加在可 utf-8 解码的文本内容前（二进制原样不动）。
_BOM = b"\xef\xbb\xbf"


def _with_bom(data: bytes) -> bytes:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    return data if data.startswith(_BOM) else _BOM + data


def upload_name(rel_path: str) -> str:
    """相对路径 → 上传文件名：`/` 编码为 `__`，原名追加 `.txt`。

    `core/login.py` → `core__login.py.txt`。basename 不够（同名不同目录会撞），
    故全路径编码；原后缀保留在中间，语言/类型信息不丢。
    """
    return rel_path.replace("/", "__") + ".txt"


@dataclass
class Bundler:
    """内存区：暂存下游传来的文件内容，校验后逐个构造直传 FilePayload。"""

    max_file_mb: float = DEFAULT_MAX_FILE_MB
    max_total_mb: float = DEFAULT_MAX_TOTAL_MB
    max_files: int = DEFAULT_MAX_FILES
    #: 已暂存的文件（去重 by name），内存区
    _staged: dict[str, bytes] = field(default_factory=dict)
    #: 合并后临时落盘的路径（上传完销毁）
    _temp_path: Path | None = None

    def stage(self, name: str, b64: str) -> None:
        """接收下游传来的文件内容（base64 解码）到内存区。

        name 为**相对路径**（合并头显示），防目录穿越/超限/重复名 → 明确抛 BundlerError。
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
            raise BundlerError(f"文件 {name!r} 超过单文件上限 （{size} 字节 > {self.max_file_mb:.0f}MB）")

    def _check_limits(self) -> None:
        """文件数/总量上限（payloads 与 merge 共用）。"""
        if len(self._staged) > self.max_files:
            raise BundlerError(f"文件数超过上限（{len(self._staged)} > {self.max_files}）")
        total = sum(len(d) for d in self._staged.values())
        if total > self.max_total_mb * 1024 * 1024:
            raise BundlerError(f"文件总量超过上限（{total} 字节 > {self.max_total_mb:.0f}MB）")

    def payloads(self) -> list[dict]:
        """内存区 → Playwright FilePayload 列表（{name, mimeType, buffer}）。

        每个文件独立上传：名字 = 相对路径编码 + 原名追加 `.txt`（见 upload_name）；
        文本内容加 UTF-8 BOM 给平台解析器明确编码信号。编码后重名 → BundlerError。
        """
        if not self._staged:
            raise BundlerError("没有文件可上传")
        self._check_limits()
        out: list[dict] = []
        seen: set[str] = set()
        for name in sorted(self._staged):
            up = upload_name(name)
            if up in seen:
                raise BundlerError(f"上传名冲突（路径编码碰撞）: {up!r} 来自 {name!r}")
            seen.add(up)
            out.append({"name": up, "mimeType": "text/plain", "buffer": _with_bom(self._staged[name])})
        return out

    def merge(self) -> str:
        """把内存区合并成一个 txt（带 `===== 路径 =====` 头）。保留作回退对比，
        直传路径不用它。"""
        if not self._staged:
            raise BundlerError("没有文件可打包")
        self._check_limits()
        parts = []
        for name in sorted(self._staged):
            parts.append(f"===== {name} =====")
            parts.append(self._staged[name].decode("utf-8", errors="replace"))
        return "\ufeff" + "\n\n".join(parts)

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
            except Exception:
                pass
            self._temp_path = None
        self._staged.clear()

    def digest(self) -> str:
        """打包内容指纹（去重缓存/日志用）。"""
        return hashlib.sha256(self.merge().encode("utf-8")).hexdigest()[:12]


def stage_from_dicts(items: list[dict]) -> Bundler:
    """从 MCP 参数 [{name, b64}, ...] 构造并暂存。

    name 为**相对路径**（如 `core/login.py`，合并头显示），b64 为 base64 内容。
    客户端读文件 + b64encode（纯代码，零 LLM token），服务端只收内容。
    """
    b = Bundler()
    for it in items or []:
        b.stage(it.get("name", ""), it.get("b64", ""))
    return b
