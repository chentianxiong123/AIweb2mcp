# DeepSeek 登录态迁移坑：复制 profile 会丢，localStorage 才是本体

> 日期：2026-12-15。事件：把用户 Edge 的登录态迁到项目 Chrome profile 时，
> DeepSeek 怎么迁都显示未登录，折腾了多轮。根因不是 cookie、不是账号掉线，
> 而是“复制 profile”这条路对 LevelDB 存储天然不可靠 + 我迁错了层。

## 1. 目标与动机

给项目 profile 续登录态：文心（百度）、豆包、元宝、千问、DeepSeek。
前四家都是 cookie 体系，迁完即已登录；只有 DeepSeek 反复显示未登录。

## 2. 资源拓扑（关键结构）

### 2.1 两类登录态，别只盯 cookie

| 平台 | 登录凭据在哪 | 备注 |
|---|---|---|
| 百度系（文心） | cookie：`BDUSS`/`PTOKEN`/`STOKEN` | passport 全套 |
| 豆包 | cookie：业务 token 类 | |
| 元宝 | cookie：`hy_token`/`hy_user` | |
| 千问 | cookie：`tongyi_sso_ticket`（HttpOnly）+ `_hash` | **后来才登录的，旧副本里没有** |
| **DeepSeek** | **cookie 里只有 5 条风控类，本来就不含登录** | 真登录在 localStorage，见下 |

DeepSeek 的登录三件套都在 `Default/Local Storage/leveldb/` 里，
origin = `https://chat.deepseek.com`：

| key | 内容 | 作用 |
|---|---|---|
| `userToken` | 64 字符加密 blob（不是明文 JWT） | 登录 token 本体 |
| `settingsJwt` | 409 字符 JWE（`alg=dir, enc=A256GCM`） | 解密 `userToken` 的钥 |
| `__appKit_userInfo` | `{"id":"<uuid>"}` | 用户标识 |

三件缺一不可；`userToken` 本身解不开 base64 就是明文——它是被
`settingsJwt` 加密过的。

### 2.2 Local Storage LevelDB 的文件布局

Chromium 的 localStorage 落盘是 LevelDB：

```
Default/Local Storage/leveldb/
  CURRENT            -> MANIFEST-023087 （当前 manifest 文件名）
  MANIFEST-023087    （记录哪些 .ldb 是 live 的）
  036959.log         （WAL，最新写入）
  036961.ldb/.962/.963/.964/.965  （SSTable，按空间拆分）
  000005.ldb         （很旧的小表）
```

条目逻辑：**同 key 取 sequence number 最大值**。旧表里的同名条目是历史值，
会被新表同名条目覆盖——看单张表会误判。

实测 DeepSeek 的 `userToken`：

- `000005.ldb`（旧表，22KB）：`{"value":null}` —— 首次访问写下的空占位
- `036962.ldb`（新表，2.1MB）：`{"value":"C0JbZDgn…（64字符）","__version":"0"}` —— 真值
- `036959.log`（WAL）：含该用户 id 的 `_userStorage` 最新写入（seq 远大于新表）

逻辑视图（按 seq 取最新）= 真值，这就是为什么真实 Edge 从来没掉过线。

## 3. 工具链

- Playwright async（经 CDP `connect_over_cdp` 连浏览器，读明文 cookie / 写 localStorage）
- 纯 Python 实现的 LevelDB table 解析：Snappy block 解压（30 行解码器）+ varint 条目解析。
  本机没有 `plyvel`/`leveldb`，且 venv 的 pip shebang 已坏（指向旧项目路径），
  所以没装库，纯手写解析——够用，见 §4 的最小脚本。
- 浏览器启动统一走 `core.browser_spec.persistent_context_kwargs()`（项目规矩，不自拼）。

## 4. 成功路径（可复现：小体积迁移法）

不需要拷 profile、不需要启 Edge 副本。两步：

### 第一步：只读解析真实 LevelDB，抽最新值的三件套

关键是**按 internal key 的 sequence 取最大值**，且 key 格式是
`_<origin>\x00\x01<key名><8字节 tag>`，tag 低字节是 type（0=删除，跳过），高 7 字节是 seq。

```python
import os, json
BASE = os.path.expanduser('~/.config/microsoft-edge/Default/Local Storage/leveldb')
# snappy_decompress / read_varint / parse_entries / all_entries 见脚本核心
# （footer 48B 含 index block handle → data block handles → 条目）
WANT = {'userToken', 'settingsJwt', '__appKit_userInfo'}
best = {}
for fname in sorted(os.listdir(BASE)):
    if not fname.endswith('.ldb'): continue
    for k, v in all_entries(os.path.join(BASE, fname)):
        if b'chat.deepseek.com' not in k: continue
        tag = int.from_bytes(k[-8:], 'little'); seq = tag >> 8
        if tag & 0xff == 0: continue          # 删除墓碑
        name = k[:-8].decode('utf-8').split('\x01')[-1]
        if name not in WANT: continue
        if name not in best or seq > best[name][0]:
            best[name] = (seq, v)
items = {}
for name, (seq, v) in best.items():
    # value 首字节：1=utf8，0=utf16le 编码标志
    items[name] = v[1:].decode('utf-8') if v[:1] == b'\x01' else v[1:].decode('utf-16-le')
```

要点：
- **只读真实目录**，不拷、不启。真实 Edge 还开着也没关系（只读文件不加锁）。
- 也可以顺带扫 `.log`（WAL）：本例 WAL 里没有这三件套（只有埋点/偏好类写入），
  但如果是刚登录完就迁，最新值可能只在 WAL 里——以 seq 为准三方合并最稳。
- 抽出来的 total 不到 600 字节。

### 第二步：种进项目 Chrome 并验证

```python
ctx = await pw.chromium.launch_persistent_context(
    **persistent_context_kwargs(user_data_dir=str(profile_dir()),
                                channel=channel(), headless=False))
page = ctx.pages[0]
await page.goto('https://chat.deepseek.com/', wait_until='domcontentloaded')
await page.evaluate("(items) => { for (const [k,v] of Object.entries(items)) localStorage.setItem(k, v); }", items)
await page.goto('https://chat.deepseek.com/', wait_until='domcontentloaded')
await page.wait_for_timeout(6000)
# 断言：url 不跳 /sign_in；localStorage userToken 长度 64；页面含“开启新对话”；无“微信扫码登录”
```

验证标准（缺一不可）：
1. 不跳 `sign_in`；
2. `userToken` 的 `value` 长度 = 64；
3. `__appKit_userInfo` 里有 id；
4. 页面文案无“微信扫码登录/请先登录”；
5. **关浏览器重开再验一次**（种入后落盘才算真迁移，不是内存态）。

落盘的备份：`data/state/deepseek-localstorage.json`（三件套原文）。

## 5. 踩坑记录（核心）

### 坑 1：复制副本验证 DeepSeek → 永远未登录

- **现象**：把 Edge `Default` 整拷到副本、CDP 启动打开 DeepSeek，
  跳 `sign_in`，`userToken` 是空、`__appKit_userInfo` 是 `{"id":null}`。
  换了几份副本都一样，看起来像“账号没登录”。
- **根因**（三层叠加）：
  1. 我第一次拷新鲜副本时为了瘦身删了副本的 `Local Storage` 目录，
     Edge 用空目录初始化了新库；
  2. 之后把真实 `.ldb` 文件塞回正在运行的副本，Edge 的 DB 启动时已打开，
     外塞文件不在 MANIFEST 引用里，被当孤儿忽略；
  3. 副本实际只剩旧表 `000005.ldb`，读到的是被覆盖的空占位 `{"value":null}`。
- **对比证据**：真实目录 11 个 leveldb 文件（5 张大表 + WAL + MANIFEST 1.3MB），
  副本只剩 3 个文件（小表 + 19 字节空 log）。不是“值丢了”，是“根本没在引用新表”。
- **解法**：不用复制验证。只读解析真实目录（§4 第一步）→ 小体积种入（第二步）。
  **复制 profile 只能当 cookie 的搬运工（SQLite 撕裂容忍度高），
  不能拿来验证 localStorage 类登录态。**

### 坑 2：只盯 cookie 判 DeepSeek 未登录

- **现象**：CDP 取到 `chat.deepseek.com` 只有 5 条 cookie
  （`ds_session_id` + `HWWAFSESID`/`smidV2` 等风控类），判“源头未登录”。
- **根因**：DeepSeek 登录不在 cookie 里（§2.1）。cookie 5 条是常态边际，
  登录靠 localStorage 三件套。
- **解法**：先查平台登录凭据落在哪一层（cookie / localStorage / IndexedDB），
  再谈迁移。查法：CDP `ctx.cookies(urls)` + 页面 `Object.keys(localStorage)`。

### 坑 3：千问“未登录”其实是我用旧副本

- **现象**：第一轮千问只有 3 条 `.aliyun.com` 访客指纹，判未登录。
- **根因**：那是登录前拷的旧副本；用户是之后才在 Edge 里登录千问的。
  重新从**当前真实目录**拷抓到 21 条，含 `tongyi_sso_ticket`（HttpOnly）。
- **解法**：迁之前先确认源头状态的时间点；源头在变时，副本永远滞后。
  优先用只读直挖（§4），没有时间差问题。

### 坑 4：LevelDB 手写解析的两个小坑

- 条目 value 首字节是编码标志：`0x01` = UTF-8，`0x00` = UTF-16LE。
  不处理会把 `settingsJwt` 解成乱码、以为值损坏。
- internal key 尾 8 字节是 `seq<<8 | type`；只按文件名新旧猜“最新”会错
  （WAL 的 seq 可能比任何 .ldb 都大）。必须按 seq 取最大，type 0（删除）要过滤。

## 6. 验证成果（证据）

- 种入前：`https://chat.deepseek.com/sign_in`，登录页文案（手机号/微信扫码）。
- 种入后刷新：停在 `https://chat.deepseek.com/`，左侧历史会话可见
  （生成日本联系人、DoH局限、骑砍联机等），`tokLen=64`，有 uid，无登录文案。
- 关浏览器重开复验：依然已登录，确认落盘。
- 同期其他四家（cookie 法）：文心/豆包/元宝/千问均在项目 Chrome 打开验证登录标志通过。

## 7. 决策记录

| 方案 | 结论 | 原因 |
|---|---|---|
| 整拷 profile 到副本验证 | ❌ 否决 | LevelDB 热拷贝撕裂 + MANIFEST 不一致，副本读不到真值（坑 1） |
| Cookie-only 迁移判登录 | ❌ 否决 | DeepSeek 登录不在 cookie（坑 2） |
| 只读解析真实 LevelDB 抽三件套 + 种入 | ✅ 采用 | 不动用户正在用的 Edge、无时间差、600 字节、验证闭环（康庄大道） |
| 在项目 Chrome 里直接扫码登录 DeepSeek | 备选，未采用 | 多一步人工动作；且登录态仍需以后续迁移/保活机制管理 |

## 8. 未解之谜 / 下一步

- `settingsJwt` 的 JWE（`alg=dir, enc=A256GCM`）过期策略未知：`userToken` 本身无
  `exp`（是加密 blob），过期由服务端在解密后判定。这份凭据能用多久未测；
  若失效，重走 §4 抽一次即可（几分钟）。
- 若以后要自动化“登录态续期”，优先考虑项目现成的扫码登录流程
  （`core/cookies.py` 的 vault/import 通道），而不是再挖 LevelDB——
  手写解析是迁移工具，不是保活机制。

## 附：最小解析器（Snappy + SSTable 条目）

```python
def snappy_decompress(d: bytes) -> bytes:
    pos = 0; shift = 0; ln = 0
    while True:
        b = d[pos]; pos += 1; ln |= (b & 0x7f) << shift; shift += 7
        if not (b & 0x80): break
    out = bytearray()
    while pos < len(d):
        t = d[pos]; pos += 1; ty = t & 3
        if ty == 0:
            l = t >> 2
            if l < 60: n = l + 1
            else: nb = l - 59; n = int.from_bytes(d[pos:pos+nb], 'little') + 1; pos += nb
            out += d[pos:pos+n]; pos += n
        elif ty == 1:
            n = ((t >> 2) & 7) + 4; off = ((t & 0xe0) << 3) | d[pos]; pos += 1
            for _ in range(n): out.append(out[-off])
        elif ty == 2:
            n = (t >> 2) + 1; off = int.from_bytes(d[pos:pos+2], 'little'); pos += 2
            for _ in range(n): out.append(out[-off])
        else:
            n = (t >> 2) + 1; off = int.from_bytes(d[pos:pos+4], 'little'); pos += 4
            for _ in range(n): out.append(out[-off])
    return bytes(out)
```

条目解析：block 尾 4 字节为 restart 计数，条目区为
`shared_varint, non_shared_varint, value_len_varint, key_delta, value` 前缀压缩序列；
footer 48 字节含 metaindex/index 两个 BlockHandle（offset/size varint 对）。
