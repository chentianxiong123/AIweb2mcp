# 文件上传（通用实现规范）

> 一套 web 稳定传文件的方法，**所有平台统一走这个实现**。
> 基类 `AsyncWebDriver.upload_file()` 已内置，新平台只需在 `platforms_data.json`
> 里配 `upload_box_selector`（或页面本来就有静态 `input[type=file]`），即可直接支持。

## 下游怎么用（MCP 层）

`webchat` 加了一个可选参数 `file`（本地文件绝对路径）：

```python
webchat(prompt="请分析这份文档", token="anon-xxx", file="/path/doc.txt")
```

- 提问**前**先上传文件到平台输入区，再发 prompt。
- 文件类型受平台白名单限制；不在白名单 → 明确抛 `UploadError`（错误码 `UPLOAD_FAILED`），**不静默跳过**。
- 代码文件（`.py`/`.ts`）多数平台不在上传白名单（实测：商汤 accept=`.pdf,.doc,.docx,.ppt,.pptx,.txt,.md,.epub,.mobi`；秘塔=图片）。**代码文件建议读内容塞进 prompt**，不走上传。

## 底层实现（`core/async_driver.py`）

基类 `AsyncWebDriver.upload_file(path)` 两条路径**自动选**，不靠猜：

### 路径 1：静态 `input[type=file]` 在 DOM（秘塔式）
```python
static_in = self.page.locator('input[type="file"]')
if await static_in.count() > 0:
    await static_in.first.set_input_files(abs_path)   # 直接设，最稳，绕过 UI
    return
```
- Playwright 会按 `accept` 校验文件类型，不符合 → 明确报错。
- 秘塔 file input `accept=image/...`（只图片）。

### 路径 2：无静态 file input → file chooser 模式（商汤式）
```python
sel = self.p.upload_box_selector          # 从 provider 配置读
box = self.page.locator(sel).first
async with self.page.expect_file_chooser(timeout=10000) as fc:
    await box.click(timeout=8000)          # 必须真实 locator.click()
chooser = fc.value                          # fc.value 是属性，不是 coroutine
await chooser.set_files(abs_path)
```
- **必须真实 `locator.click()`**：JS `dispatchEvent` 不被 React 组件接收（实测 `no-chooser:TimeoutError`）。
- **file input 是点击后动态创建**的（商汤式）：探测时看不到，accept 只在点击后暴露。
- `expect_file_chooser()` 接住系统文件选择调用 → `chooser.set_files(本地绝对路径)`。

## 平台配置（`platforms_data.json`）

每个平台在 provider 里加（可省略，省略=不支持上传）：

```json
"upload_box_selector": "[class*='QuestionInput_v2_uploadBox' i]"
```

商汤已配（实测可上传 txt/pdf/doc/md 等，.py/.ts 不在白名单）。

## 失败语义（不静默）

| 情况 | 行为 |
|---|---|
| 文件不存在 | `UploadError("文件不存在: ...")` |
| 无静态 file input 且未配 `upload_box_selector` | `UploadError`（平台未支持上传） |
| 上传框选择器不出现 | `UploadError` |
| 点击后 file chooser 未弹出 | `UploadError` |
| 文件类型不在平台 accept 白名单 | `UploadError`（Playwright 校验） |

所有失败**明确抛错**，错误码 `UPLOAD_FAILED`，不假装成功。

## 测试

`tests/test_upload_file.py`：覆盖两条路径 + 失败路径（6 例）。

## 验证记录（实测）

- **商汤**（`upload_box_selector` 已配）：本地 `local_test.txt` → file chooser 接住 → 文件名上屏、正在解析，无报错 ✅
- **秘塔**：静态 file input 只图片（accept=image/*），.py 塞入但前端不处理；图片走路径 1 ✅

## 商汤两入口分工（实测，禁止混用）

配置里只有一个 `upload_box_selector`，命中两个同类元素时必须按序号区分：

| 下标 | 用途 | accept |
|---|---|---|
| 0 | 文档（txt/pdf/doc/md 合并包必须走这里） | `.pdf,.doc,.docx,.ppt,.pptx,.txt,.md,.epub,.mobi` |
| 1 | 图片 | `.png,.jpg,.jpeg,.webp` |

基类 `_choose_upload_target` 返回 `.first`，恰是文档入口；不要为了“试试图片”在文档轮里点第二次。需要图片时由图片专用路径单独选择下标 1，两类不得同轮混发。
