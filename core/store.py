"""统一存储层：全仓唯一的 JSON/JSONL 读写与 data/ 路径常量。

规范（全仓唯一入口，禁止各模块自拼路径、自写 json.loads/dumps）：
- 路径常量只在此定义（DATA_DIR 及各文件）；config 只做 re-export 兼容。
- 读写统一走 read_json / write_json / read_jsonl / append_jsonl：
  统一 utf-8、统一 ensure_ascii=False、原子写（临时文件 + os.replace，
  防写一半崩溃留半文件）。失败一律明确抛错，不静默吞（调用方需要
  容错时自己 catch 并说明业务语义，如「损坏回退默认」）。
- 纯数据 + 纯函数，无业务状态 → 基础层，任何模块可 import，无循环依赖。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TypeVar

ROOT: Path = Path(__file__).resolve().parent.parent
# 数据目录可用环境变量覆盖（测试用隔离目录，不碰真实数据）
DATA_DIR: Path = Path(os.environ.get("AIWEB2MCP_DATA_DIR", ROOT / "data"))
PROFILES_DIR: Path = Path(os.environ.get("AIWEB2MCP_PROFILES_DIR", DATA_DIR / "profiles"))
LOGS_DIR: Path = DATA_DIR / "logs"
PLATFORM_DATA: Path = Path(os.environ.get("AIWEB2MCP_PLATFORM_DATA", ROOT / "platforms_data.json"))

for _d in (DATA_DIR, PROFILES_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

T = TypeVar("T")


def read_json(path: Path, *, _type: type[T] | None = None) -> T:
    """读整个 JSON 文件（不存在/损坏 → 原样抛错，由调用方决定容错语义）。"""
    return json.loads(Path(path).read_text(encoding="utf-8"))  # type: ignore[return-value]


def write_json(path: Path, obj: object, *, indent: int | None = 2) -> None:
    """原子写 JSON：tmp 文件写满 → os.replace，避免半写损坏。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, ensure_ascii=False, indent=indent)
    tmp_obj = NamedTemporaryFile(  # noqa: SIM115 - delete=False 自行管理清理，下方 with 已闭合
        mode="w+", encoding="utf-8", dir=str(p.parent), delete=False, suffix=".tmp"
    )
    tmp = tmp_obj.name
    try:
        with tmp_obj as fh:
            fh.write(text)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_jsonl(path: Path) -> list[T]:
    """逐行读 JSONL（空行跳过；单行损坏明确抛错）。"""
    out: list[T] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))  # type: ignore[arg-type]
    return out


def append_jsonl(path: Path, obj: object) -> None:
    """追加一行 JSONL（日志/事件流用；文件不存在则创建）。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj, ensure_ascii=False) + "\n")
