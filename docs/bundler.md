# 多文件直传（改名 .txt，下游屏蔽）

> 2026-12 | `core/bundler.py` | `webchat(files=[...])`

下游 agent 想让人工分析它引用的源码，但**网页平台只吃 `.txt`/`.pdf`/`.doc`，不吃 `.py`/`.ts`**（只按后缀放行）。
本模块让下游**只传文件内容**，服务端把每个文件**独立直传**、原名追加 `.txt` 后缀——下游完全不感知白名单/平台限制。
已实测商汤（`test2-c9a87cdc`）：aaa/utils.py、bbb/utils.py（同名不同目录）、guide/story.txt 三文件
改名直传后模型逐个抄回 CODEWORD，路径编码避免同名撞名。


## 下游用法（只需一个 MCP 调用）

```python
webchat(
    prompt="分析这两个文件的实现",
    token="...",
    files=[
        {"name": "src/a.py", "b64": "<base64内容>"},
        {"name": "src/b.ts", "b64": "<base64内容>"},
    ],
)
```

- **只传内容，不传路径**：不依赖"下游和服务端同机"（跨机可用，比路径方案通用）
- **语言不限**：任何文本源码（.py/.ts/.go/.rs/...）都能打包，服务端按文本合并
- **与 `file` 互斥**：传了 `files` 就忽略 `file`

## 服务端流程（**不落盘**，内存 FilePayload 直传）

```
files=[{name, b64}, ...]
   │
   ├─ 1. 内存区暂存（core/bundler.Bundler._staged，不落盘）
   ├─ 2. base64 解码 + 校验（目录穿越/重复名/超限 → BundlerError）
   ├─ 3. 逐个改名直传：相对路径 `/`→`__`、原名追加 `.txt`（core/login.py→core__login.py.txt）
   ├─ 4. 编码成 bytes → Playwright **FilePayload 列表** [{name, mimeType, buffer}, ...]（内存，不落盘）
   ├─ 5. upload_payloads() → 平台原生多文件接收（商汤文档口 multiple=True）→ 发 prompt → 拿回答
   └─ 6. finally：destroy()（清空内存区；无临时文件需删）
```

**不落盘为什么可行**：Playwright 的 `set_files`/`set_input_files` **原生接受 FilePayload**
`{name, mimeType, buffer}`（bytes），所以完全不需要临时文件——buffer 直接进浏览器。
已实测商汤（file chooser 模式）走 `chooser.set_files(FilePayload 列表)` 成功，跑前跑后
`/tmp` 零残留。

> 回退：合并成单个 txt 的 `Bundler.merge()` 仍保留（旧聚合路径），万一某平台不支持
> 多文件 multiple 可切回单文件聚合；主路径是直传。

## 失败语义（明确报错，不静默）

| 情况 | 错误码 | 说明 |
|---|---|---|
| 文件名为空 / base64 解码失败 | `BUNDLE_FAILED` | 明确抛 BundlerError |
| 目录穿越（`../`） | `BUNDLE_FAILED` | 防读敏感文件 |
| 重复文件名 | `BUNDLE_FAILED` | 去重冲突 |
| 单文件超限（默认 2MB） | `BUNDLE_FAILED` | base64 膨胀 33%，MCP 消息体积约束 |
| 总量超限（默认 25MB） | `BUNDLE_FAILED` | 平台文档上传上限内（秘塔 30M） |
| 文件数超限（默认 50） | `BUNDLE_FAILED` | 平台单次 50 文档 |
| 上传失败 | `UPLOAD_FAILED` | 复用 file chooser 上传链路 |

## 边界

- **base64 膨胀 33%**：1MB 源码 → 1.33MB 字符串。单文件建议 < 2MB、总量 < 5MB（MCP streamable HTTP 请求体约束）
- **只收文本**：不做二进制判定，文本加 UTF-8 BOM 防解析乱码、二进制原样；下游传什么传什么，平台白名单兜底（非白名单 → `UPLOAD_FAILED`）
- **销毁保证**：`destroy()` 在 `finally` 调用（幂等），异常也不留临时文件/内存残余

## 测试

`tests/test_bundler.py` 14 例：
- 合并成 txt（带 `=====` 头、顺序）
- base64 失败/空名/目录穿越/重复名 → BundlerError
- 单文件/总量/文件数超限 → BundlerError
- 临时落盘 + 销毁（unlink + 清空、幂等）
- `stage_from_dicts` 从 MCP 参数构造、`digest` 稳定

## 真实验证（商汤 test 会话）

`webchat(files=[{name:demo/a.py, b64}, {name:demo/b.ts, b64}])`：
- 返回 `a.py 里定义的函数名是 hello，b.ts 导出的常量值是 42` ✅
- 下游只传内容，服务端合并上传，用完销毁
