"""平台配置与全局设置。

数据来源：platforms_data.json（功能性事实：各网页版平台的选择器/URL/正则，
实测回填，不含任何受版权保护的表达性代码）。本模块只做数据结构定义与加载。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from core.settings_model import Settings
from core.store import DATA_DIR, LOGS_DIR, PLATFORM_DATA, PROFILES_DIR, ROOT, read_json, write_json

# 路径常量唯一定义在 core.store；此处 re-export 供历史 import 路径兼容。


@dataclass
class Provider:
    """一个网页版平台的配置（全部来自纯数据 JSON，归一化契约见 validate）。

    **只保留代码真正读取的字段**——声明了没人用的字段是死代码，
    会让读配置的人以为它生效了。

    平台契约分级（validate 强制，全平台统一）：
    - 【必填】name / url / input_selector / message_list_selector /
      user_message_selector（observer 发送确认，缺则旧答案冒充——秘塔实翻车）；
      ready_selector 缺省回退 input_selector。
    - 【登录判定】logged_in_selector / logged_out_selector 至少配一边
      （两边都空 = check_logged_in 无法判断，抛 SelectorError）。
    - 【会话续接二选一】URL 型：conversation_id_pattern + conversation_url_fmt；
      标题型：driver 声明 session_by_url=False（如商汤，配置里两项可留默认但无效，
      validate 只在 URL 型驱动上强制 pattern/fmt）。判定型以注册表 driver 类为准，
      配置层只做字段完整性自检（见 _validate_session_contract）。
    - 【生成判定】generating_selector 配了走生成信号判稳；空则走
      fallback_stable_rounds 文本稳定判稳（两条路都显式，缺省不静默）。
    - 【能力面】models / options / 上传四件套：缺省 = 未声明该能力（运行时明确
      报 NOT_SUPPORTED / NOT_MAINTAINED，不静默跳过）。声明则结构必须完整
      （models 含 list+default；上传 declared 时 box 选择器必填）。
    """

    key: str = ""
    name: str = ""
    desc: str = ""  # 极简能力说明，由用户在平台配置里自己填
    url: str = ""
    input_selector: str = ""
    pick_largest_input: bool = False
    open_new_chat: bool = True
    # 新对话入口（2026-12-16 统一：原来三个平级字段 new_chat_button_text /
    # new_chat_shortcut / new_chat_selector，现在一个结构化字段）
    #   selector：CSS 定位（优先，最稳）
    #   text：按钮文案包含匹配（次选）
    #   shortcut：键盘快捷键（兜底，如 Control+j）
    # 驱动按 selector → text → shortcut 依次尝试，全失败才报错。
    new_chat: dict = field(default_factory=dict)

    # -- 兼容属性：老的 3 个平级字段（2026-12-16 收进 new_chat 结构）--
    @property
    def new_chat_button_text(self) -> str:
        return str(self.new_chat.get("text") or "")

    @property
    def new_chat_shortcut(self) -> str:
        return str(self.new_chat.get("shortcut") or "")
    send_selector: str = ""
    message_list_selector: str = ""
    last_message_only: bool = False
    exclude_selectors: tuple = ()
    generating_selector: str = '[class*="loading" i]'
    # 完成态文本信号（如 Kimi「思考已完成」）：状态元素出现该文本即判本轮答完，
    # 与 generating_selector（生成中可见）对称；两者皆空才走 fallback 文本稳定。
    done_text: str = ""
    anchor_normalize: bool = True
    answer_max_len: int = 4000
    fallback_stable_rounds: int = 0
    # 快速模式（仅 mock/测试用）：关拟人延迟/缩短等待。真实平台默认关。
    fast_mode: bool = False
    headless: bool | None = None
    ready_selector: str = ""
    conversation_id_pattern: str = r"/chat/(\d+)"
    conversation_url_fmt: str = "{base}/{id}"
    logged_in_selector: str = ""
    logged_out_selector: str = ""
    # 免登录平台（无账号体系，如 Jimmy）：公开声明后 check_logged_in 直接判已登录；
    # 未声明且双空 = 契约违规（见 validate）。声明免登录必须有实测依据。
    login_free: bool = False
    answer_selector: str = ""
    # 用户消息区选择器（observer 发送确认：本轮 prompt 落库后才允许判完成）。
    # 配了走精确匹配，未配走消息区包含兜底（见 async_driver observer）。
    user_message_selector: str = ""
    # ── 能力选择：严格按维度分类（见 docs/platform-models-paradigm.md）──
    # 模型（model）= 唯一互斥维度：主体能力档，同一时刻只有一个生效。
    #   如秘塔 简洁/深入/深度研究；商汤 SenseNova-V6.5-Pro/-Video-Beta（视频能力是模型本身）。
    # 选型（options）= 多个独立维度，每个维度内部单选、维度之间可叠加：
    #   - type=toggle：开关型（值如 开/关），多个开关可同时开，如商汤 深度思考、联网。
    #   - type=single：范围型（值如 全网/文库/学术），维度内互斥单选，如秘塔 搜索范围。
    # 禁用项（disabled）= 未维护的模型或选型值：列出来占位（控制台看得见），但不可选；
    #   选中 → 明确报 NOT_MAINTAINED，不静默跑偏。禁用判定 = 不在 `maintained` 列表里。
    models: dict = field(default_factory=dict)  # 互斥维度：list / default / maintained / selector
    options: dict = field(default_factory=dict)  # 独立维度集：{名: type/list/default/maintained/selector}
    # -- 思考区 / 引用来源（对齐 OpenAI 协议的 reasoning + 检索注入）--
    # 思考区：容器选择器（折叠+展开都算）；toggle 空=不需展开（默认展开）
    thinking_selector: str = ""
    thinking_toggle_selector: str = ""
    thinking_body_selector: str = ""
    # 联网搜索来源（可展开）：搜索提示条（点击展开）+ 展开后的内容容器 + 来源条目
    websearch_bar_selector: str = ""
    websearch_content_selector: str = ""
    # 来源条目（reference-popover）：DOM 只渲染标题/域名，URL 藏在 React fiber props，
    # 需按条目嗅探（见 SenseTimeAdapter._read_messages）。空 = 不嗅探（来源 url 留空）。
    websearch_ref_selector: str = ""
    # 旧死字段清理注记（2026-12）：sources_item_selector / source_fields /
    # sources_trigger_selector 曾在此声明但无代码读取（死字段），已删。
    # 来源现在走归档 API 路线（MetasoAdapter._source 从 references 取）；
    # 数据文件里残留的同名字段会被 from_json 跳过（hasattr 为 False，不写入 Provider）。

    # ── 文件上传（通用 file chooser 模式，见 docs/file-upload.md）──
    # 上传框选择器：点击它会弹出浏览器系统文件选择（file chooser）。
    # 部分平台（如商汤）的 file input 是**点击后动态创建**的，探测时看不到，
    # 所以不能靠 input[type=file] 直接定位，必须走「真实点击上传框 → 接住 file chooser」。
    # 空 = 该平台未配上传能力（调 upload_file 会明确报 NOT_SUPPORTED）。
    # 上传框选择器已收进 upload 结构（box_selector，见下方兼容属性）。
    # 菜单两段式上传（千问式）：点触发器展开菜单 → 点对应项才挂出 input。
    # 触发器/菜单项选择器已收进 upload 结构（menu_selector/menu_doc/menu_image，
    # 见下方兼容属性）；静态/直弹 chooser 两路优先于菜单路。
    # 平台上传性质（2026-12-16 收进一个结构：原来 4 个平级字段
    # upload_doc_accept / upload_image_accept / upload_image_box_index /
    # upload_mixed_allowed → upload:{doc_accept, image_accept, image_box_index,
    # mixed_allowed}，与 new_chat 同风格；单一真相源在 core/upload_policy.py）
    # - doc_accept：文档口后缀白名单（小写带点）。空 = 文档直传不支持。
    # - image_accept：图片口后缀白名单。空 = 图片不支持。
    # - image_box_index：图片口在 upload_box_selector 命中集中的下标
    #   （商汤双入口 0=文档 1=图片）；None = 图片走静态 input 或与文档同口。
    # - mixed_allowed：文档+图片同轮混发是否允许（默认禁止，商汤实测串味）。
    upload: dict = field(default_factory=dict)

    # -- 兼容属性：老的平级字段（2026-12-16 收进 upload 结构）--
    @property
    def upload_doc_accept(self) -> tuple:
        return tuple(self.upload.get("doc_accept") or ())

    @property
    def upload_image_accept(self) -> tuple:
        return tuple(self.upload.get("image_accept") or ())

    @property
    def upload_image_box_index(self) -> int | None:
        idx = self.upload.get("image_box_index")
        return None if idx is None else int(idx)

    @property
    def upload_mixed_allowed(self) -> bool:
        return bool(self.upload.get("mixed_allowed", False))

    # 菜单两段式上传（千问式）：点触发器展开菜单 → 点对应项才挂出 input。
    @property
    def upload_box_selector(self) -> str:
        return str(self.upload.get("box_selector") or "")

    @property
    def upload_menu_selector(self) -> str:
        return str(self.upload.get("menu_selector") or "")

    @property
    def upload_menu_doc(self) -> str:
        return str(self.upload.get("menu_doc") or "")

    @property
    def upload_menu_image(self) -> str:
        return str(self.upload.get("menu_image") or "")

    @classmethod
    def from_json(cls, key: str, data: dict) -> Provider:
        p = cls(key=key)
        legacy_upload = {
            "upload_doc_accept": "doc_accept",
            "upload_image_accept": "image_accept",
            "upload_image_box_index": "image_box_index",
            "upload_mixed_allowed": "mixed_allowed",
            "upload_menu_selector": "menu_selector",
            "upload_menu_doc": "menu_doc",
            "upload_menu_image": "menu_image",
            "upload_box_selector": "box_selector",
        }
        legacy_new_chat = {
            "new_chat_button_text": "text",
            "new_chat_shortcut": "shortcut",
            "new_chat_selector": "selector",
        }
        for k, v in data.items():
            if k in legacy_upload:
                # 老字段（2026-12-16 收进 upload 结构）→ 折叠，不 setattr（property 无 setter）
                p.upload.setdefault(legacy_upload[k], v)
                continue
            if k in legacy_new_chat:
                # 老字段（2026-12-16 收进 new_chat 结构）→ 折叠
                p.new_chat.setdefault(legacy_new_chat[k], v)
                continue
            if hasattr(p, k) and k not in ("key",):
                setattr(p, k, v)
        return p

    # ── 归一化契约校验（全平台统一，加载即验）──
    REQ_FIELDS = ("name", "url", "input_selector", "message_list_selector", "user_message_selector")

    def validate(self, *, session_by_url: bool = True) -> list[str]:
        """返回契约违规清单（空 = 合规）。不抛错——由 load_providers 汇总后一次报错。

        session_by_url: 该平台驱动的会话定位方式（注册表 driver 类属性）。
        URL 型必须配 pattern+fmt；标题型（False）跳过这两项。
        """
        errs: list[str] = []
        for f in self.REQ_FIELDS:
            if not getattr(self, f):
                errs.append(f"必填字段缺失: {f}")
        if not self.login_free and not self.logged_in_selector and not self.logged_out_selector:
            errs.append(
                "登录判定双空: logged_in/logged_out 至少配一边（或 login_free=true 声明免登录）"
            )
        if session_by_url:
            if not self.conversation_id_pattern:
                errs.append("URL 型会话缺 conversation_id_pattern")
            if not self.conversation_url_fmt:
                errs.append("URL 型会话缺 conversation_url_fmt")
        # 生成判定：生成信号 / 完成文本 / 文本稳定轮数 至少一条显式
        if not self.generating_selector and not self.done_text and not self.fallback_stable_rounds:
            errs.append("生成判定缺失: generating_selector/done_text/fallback_stable_rounds 至少配一个")
        # 答案提取策略（A4b）：直取 answer_selector 或切分 last_message_only 二选一显式
        if not self.answer_selector and not self.last_message_only:
            errs.append("提取策略缺失: answer_selector 与 last_message_only 至少声明一个")
        # 能力面结构完整性（声明了就必须完整）
        if self.models:
            if not self.models.get("list"):
                errs.append("models 已声明但缺 list")
            if not self.models.get("default"):
                errs.append("models 已声明但缺 default")
            if not self.models.get("selector"):
                errs.append("models 已声明但缺 selector（切换元素，含 {model} 占位）")
        for opt_name, cfg in (self.options or {}).items():
            if (cfg.get("type") or "") == "single" and (not cfg.get("selector") or not cfg.get("item_selector")):
                errs.append(f"选型「{opt_name}」single 型缺 selector/item_selector")
        # 思考区 / 联网来源三件组（声明即完整，见 platform-contract A5）
        if (self.thinking_toggle_selector or self.thinking_body_selector) and not self.thinking_selector:
            errs.append("思考区已声明 toggle/body 但缺 thinking_selector 容器")
        if self.websearch_bar_selector and not self.websearch_content_selector:
            errs.append("联网来源已声明 bar 但缺 websearch_content_selector")
        if (self.upload_doc_accept or self.upload_image_accept) and not (
            self.upload_box_selector or self.upload_menu_selector
        ):
            errs.append("上传已声明白名单但缺 upload_box_selector/upload_menu_selector")
        return errs


_cache: dict[str, Provider] | None = None


def load_providers() -> dict[str, Provider]:
    """加载全部平台配置（进程内缓存）。加载即跑归一化契约校验，违规一次报全。"""
    global _cache
    if _cache is None:
        raw = json.loads(PLATFORM_DATA.read_text(encoding="utf-8"))
        _cache = {k: Provider.from_json(k, v) for k, v in raw.items()}
        _validate_all_contracts(_cache)
    return _cache


def _validate_all_contracts(providers: dict[str, Provider]) -> None:
    """全平台契约校验（docs/platform-contract.md）：已注册平台严格拦截，未注册平台警告放行。

    - 已注册（core.platforms 注册表有 driver）：违规一次报全并抛错，不带病上线。
    - 未注册（仅配置残留稿）：只打印警告、不拦启动——摸清一家注册一家，
      不假装全齐；条目须带 verification_note 标明状态（校验一并检查）。
    会话型以注册表 driver 的 session_by_url 为准（标题型跳过 URL 两项）。
    """
    from core.platforms import get_driver as _get_driver_cls  # 延迟 import 破循环
    from core.platforms import registered_platforms

    registered = set(registered_platforms())
    problems: list[str] = []
    for key, prov in providers.items():
        try:
            by_url = bool(getattr(_get_driver_cls(key), "session_by_url", True))
        except Exception:
            by_url = True
        errs = prov.validate(session_by_url=by_url)
        if key in registered:
            problems += [f"[{key}] {e}" for e in errs]
        elif errs:
            import warnings

            warnings.warn(f"[未注册] 平台 {key} 契约不完整: {'; '.join(errs)}", stacklevel=2)
    if problems:
        raise ValueError("平台配置不合规（归一化契约，见 docs/platform-contract.md）:\n" + "\n".join(problems))


def reload_providers() -> None:
    """清平台配置缓存（改完 platforms_data.json 必须调，否则读到旧的）。"""
    global _cache
    _cache = None


def _write_platforms(raw: dict) -> None:
    """写回平台配置（indent=1，与原文件格式一致，避免 git diff 被缩进重排污染）。"""
    PLATFORM_DATA.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")


def selector_candidates(value) -> list[str]:
    """把 selector 配置归一化为候选列表（Web MCP Coder 风格抗改版）。

    平台改版常只改 DOM 结构的一个变体，单 selector 一改就崩。支持配置写成
    数组（或分号分隔串），驱动逐个试、第一个命中的用——一个变体挂了自动退下一个。
    接受："sel" / ["a", "b"] / "a; b" → ["a", "b"]。空返回 []。
    """
    if not value:
        return []
    parts = list(value) if isinstance(value, (list, tuple)) else str(value).split(";")
    seen: set[str] = set()
    out: list[str] = []
    for s in parts:
        s = str(s).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def platform_models(key: str) -> dict:
    """某平台支持的模式（模型）配置：{list, default, meta, selector}。"""
    p = get_provider(key)
    m = p.models or {}
    # maintained 缺省 = 全维护（兼容秘塔等未显式声明的平台）
    return {
        "list": list(m.get("list") or []),
        "default": m.get("default") or "",
        "maintained": list(m.get("maintained") or m.get("list") or []),
        "meta": dict(m.get("meta") or {}),
        "selector": m.get("selector") or "",
    }


def save_platform_models(key: str, models: dict) -> dict:
    """保存某平台支持的模式（模型）配置，写回 platforms_data.json。

    只改 list / default / meta（UI 可编辑的部分）；
    selector 是驱动内部配置（CSS 选择器），不给 UI 改，原样保留。
    list 为空是合法状态（该平台无模式概念）→ 写回 models: null。
    """
    raw = json.loads(PLATFORM_DATA.read_text(encoding="utf-8"))
    if key not in raw:
        raise KeyError(f"未知平台: {key}")
    old = raw[key].get("models") or {}
    names = [str(x).strip() for x in (models.get("list") or []) if str(x).strip()]
    if len(set(names)) != len(names):
        raise ValueError("模式名重复")
    # 空态 = 该平台无模式概念：把字段删掉（比写 null 更干净，不留痕）
    if not names:
        raw[key].pop("models", None)
        _write_platforms(raw)
        reload_providers()
        return platform_models(key)
    meta_in = models.get("meta") or {}
    meta_out = {}
    for n in names:
        old_meta = (old.get("meta") or {}).get(n) or {}
        new_meta = meta_in.get(n) or {}
        meta_out[n] = {
            "desc": str(new_meta.get("desc", old_meta.get("desc", ""))),
            "speed": str(new_meta.get("speed", old_meta.get("speed", ""))),
        }
    default = str(models.get("default") or "")
    if default not in names:
        default = names[0]
    # maintained：取入参；**不传 = 保留原值**（roundtrip 字节级还原，不擅自"全维护"）。
    # 原值也没有 → 回退全维护（不写空，避免"未维护=禁用项"语义凭空消失）。
    maintained = [x for x in (str(v).strip() for v in (models.get("maintained") or [])) if x]
    if not maintained:
        maintained = list(old.get("maintained") or [])
    maintained = [x for x in maintained if x in names]  # 清单外的维护标记无意义，丢弃防脏数据
    if not maintained:
        maintained = names
    if default not in maintained:
        raise ValueError(f"当前模型「{default}」未维护（禁用项不能设为当前模型）")
    raw[key]["models"] = {
        "list": names,
        "default": default,
        "maintained": maintained or names,
        # 驱动配置：显式带用 payload，否则保留原值（UI 不改）；models 声明契约必填 selector
        "selector": str(models.get("selector") or old.get("selector") or ""),
        "meta": meta_out,
    }
    _write_platforms(raw)
    reload_providers()
    return platform_models(key)


def platform_options(key: str) -> dict:
    """某平台全部选型维度：{name: {type, list, default, maintained, selector}}。

    type=toggle：开关维度，多个开关可叠加（深度思考/联网）；
    type=single：范围维度，维度内互斥单选（搜索范围）。旧数据无 type 时按 toggle 兼容。
    """
    p = get_provider(key)
    o = p.options or {}
    out = {}
    for name, cfg in o.items():
        out[name] = {
            "type": cfg.get("type") or "toggle",
            "list": list(cfg.get("list") or []),
            "default": cfg.get("default") or "",
            "maintained": list(cfg.get("maintained") or []),
            "selector": cfg.get("selector") or "",
            "item_selector": cfg.get("item_selector") or "",
        }
    return out


def save_platform_options(key: str, options: dict) -> dict:
    """保存某平台的选型（叠加开关）配置，写回 platforms_data.json。

    UI 只改 name / type / list / default / maintained；selector 是驱动配置，原样保留。
    options 空 = 该平台无选型维度 → 写回 options: null。
    """
    raw = json.loads(PLATFORM_DATA.read_text(encoding="utf-8"))
    if key not in raw:
        raise KeyError(f"未知平台: {key}")
    old = raw[key].get("options") or {}
    items = options.get("options") or []
    new_options = {}
    for it in items:
        name = str(it.get("name") or "").strip()
        if not name:
            continue
        valid = [str(x).strip() for x in (it.get("list") or []) if str(x).strip()]
        if not valid:
            continue
        if len(set(valid)) != len(valid):
            raise ValueError(f"选型「{name}」值重复")
        default = str(it.get("default") or "")
        if default and default not in valid:
            raise ValueError(f"选型「{name}」默认 `{default}` 不在可选 {valid} 里")
        opt_type = str(it.get("type") or (old.get(name) or {}).get("type") or "toggle")
        if opt_type not in ("toggle", "single"):
            raise ValueError(f"选型「{name}」类型非法: {opt_type}（只能 toggle/single）")
        maintained = [str(x).strip() for x in (it.get("maintained") or []) if str(x).strip()]
        if default and maintained and default not in maintained:
            raise ValueError(f"选型「{name}」默认 `{default}` 未维护（禁用值不能设为默认）")
        old_cfg = old.get(name) or {}
        new_options[name] = {
            "type": opt_type,
            "list": valid,
            "default": default,
            "maintained": maintained,
            # 驱动配置：显式带（payload）用 payload，否则保留原值（UI 不改）；
            # single 型契约必填 selector+item_selector，缺任一 reload 契约校验拦（已注册平台严格）。
            "selector": str(it.get("selector") or old_cfg.get("selector") or ""),
            "item_selector": str(it.get("item_selector") or old_cfg.get("item_selector") or ""),
        }
    if not new_options:
        raw[key].pop("options", None)
    else:
        raw[key]["options"] = new_options
    _write_platforms(raw)
    reload_providers()
    return platform_options(key)


def rename_platform_model(key: str, old: str, new: str) -> dict:
    """重命名模式。"""
    new = new.strip()
    if not new:
        raise ValueError("新名字不能为空")
    models = platform_models(key)
    if old not in models["list"]:
        raise ValueError(f"模式不存在: {old}")
    if new in models["list"] and new != old:
        raise ValueError(f"模式已存在: {new}")
    names = [new if n == old else n for n in models["list"]]
    meta = dict(models["meta"])
    if old in meta:
        meta[new] = meta.pop(old)
    models["list"] = names
    models["meta"] = meta
    if models["default"] == old:
        models["default"] = new
    return save_platform_models(key, models)


def drop_platform_model(key: str, name: str) -> dict:
    """删除模式；删到最后一个时，该平台回到「无模式概念」态（models: null）。"""
    models = platform_models(key)
    if name not in models["list"]:
        raise ValueError(f"模式不存在: {name}")
    models["list"] = [n for n in models["list"] if n != name]
    models["meta"] = {k: v for k, v in models["meta"].items() if k != name}
    if not models["list"]:
        models["default"] = ""
    elif models["default"] == name:
        models["default"] = models["list"][0]
    return save_platform_models(key, models)


def get_provider(key: str) -> Provider:
    providers = load_providers()
    if key not in providers:
        raise KeyError(f"未知平台: {key}（可用: {', '.join(providers)}）")
    return providers[key]


# ---------------------------------------------------------------------------
# 全局设置（data/settings.json）：浏览器选择 / 无头模式
# ---------------------------------------------------------------------------

SETTINGS_FILE: Path = DATA_DIR / "settings.json"
# 兼容旧名：设置模式与默认值唯一定义在 core.settings_model.Settings
DEFAULT_SETTINGS = Settings().model_dump()


def _settings() -> dict:
    """读盘上设置并套默认值；文件不存在/损坏时回退全默认（不抛，界面不能因配置损坏全崩）。"""
    try:
        return {**DEFAULT_SETTINGS, **read_json(SETTINGS_FILE)}
    except Exception:
        return dict(DEFAULT_SETTINGS)


def _save_settings(s: dict) -> None:
    write_json(SETTINGS_FILE, s)


def _update(**kw) -> None:
    """校验后写（Pydantic 模式拦截非法值：明确抛 ValidationError，不静默修正）。"""
    model = Settings(**{**_settings(), **kw})
    _save_settings(model.model_dump())


def get_browser() -> str:
    return _settings()["browser"]


def set_browser(value: str) -> None:
    _update(browser=value)


def get_headless() -> bool:
    return bool(_settings()["headless"])


def set_headless(flag: bool) -> None:
    _update(headless=bool(flag))


def get_cdp_url() -> str:
    """CDP 地址；非空 = 连接已打开的真浏览器（复用其登录态）。"""
    return str(_settings().get("connect_cdp", ""))


def set_cdp_url(url: str) -> None:
    _update(connect_cdp=url.strip())


def get_idle_token_ttl() -> float:
    """calls=0 空 token 多少小时后自动清（0=不清理）。"""
    return float(_settings().get("idle_token_ttl", 1.0))


def get_mode() -> str:
    """运行模式：persistent=自带profile / cdp=连真浏览器。"""
    m = str(_settings().get("mode", "persistent"))
    return m if m in ("persistent", "cdp") else "persistent"


def set_mode(value: str) -> None:
    _update(mode=value)


def get_interval() -> tuple[float, float]:
    """提问间隔（秒）：(min, max)，每次提问前随机等待，风控降频。"""
    s = _settings()
    lo = float(s.get("min_interval", 5.0))
    hi = float(s.get("max_interval", 15.0))
    if hi < lo:
        lo, hi = hi, lo
    return lo, hi


def set_interval(min_sec: float, max_sec: float) -> None:
    _update(min_interval=float(min_sec), max_interval=float(max_sec))


def get_typing() -> tuple[int, int, int]:
    """打字拟人三元组：(max_len, delay_min_ms, delay_max_ms)。

    max_len = 阈值内逐字手打、超过直接 fill 粘贴（长文手打必超时）。
    间隔每次随机抖动 + 偶发停顿（见 async_driver._human_type），匀速最假。
    """
    s = _settings()
    lo = int(s.get("typing_delay_min_ms", 45))
    hi = int(s.get("typing_delay_max_ms", 180))
    if hi < lo:
        lo, hi = hi, lo
    return int(s.get("typing_max_len", 15)), lo, hi


def set_typing(max_len: int, delay_min_ms: int, delay_max_ms: int) -> None:
    _update(
        typing_max_len=int(max_len),
        typing_delay_min_ms=int(delay_min_ms),
        typing_delay_max_ms=int(delay_max_ms),
    )


def get_archive_delay() -> int:
    """归档慢速间隔：每个会话提取之间的固定等待（毫秒）。

    0 = 不等待（mock/测试）。默认 1500ms——参考项目 1200ms，用户数据巨多
    时宁可慢（绝不并发打，单归档串行 + 此间隔）。
    """
    return max(0, int(_settings().get("archive_page_delay_ms", 1500)))


def set_archive_delay(ms: int) -> None:
    _update(archive_page_delay_ms=int(max(0, ms)))


def get_api_request_delay() -> int:
    """归档 API 版每请求限速间隔（毫秒）。0=关闭。默认 1000ms。"""
    return max(0, int(_settings().get("api_request_delay_ms", 1000)))


def set_api_request_delay(ms: int) -> None:
    _update(api_request_delay_ms=int(max(0, ms)))


def get_timeout() -> float:
    """等回答超时（秒）。"""
    return float(_settings().get("timeout", 180.0))


def set_timeout(sec: float) -> None:
    _update(timeout=float(sec))


# ---- 监听 / 通知 / 日志 / 界面 ----
def get_host() -> str:
    return str(_settings().get("host", "127.0.0.1"))


def get_port() -> int:
    return int(_settings().get("port", 8789))


def get_notify() -> bool:
    return bool(_settings().get("notify", True))


def get_notify_flags() -> dict:
    s = _settings()
    return {
        k: bool(s.get(k, d))
        for k, d in (
            ("notify", True),
            ("notify_captcha", True),
            ("notify_success", False),
            ("notify_failure", True),
        )
    }


def set_notify_flags(d: dict) -> None:
    kw = {k: bool(d[k]) for k in ("notify", "notify_captcha", "notify_success", "notify_failure") if k in d}
    if kw:
        _update(**kw)


def set_notify(on: bool) -> None:
    _update(notify=bool(on))


def get_max_log() -> int:
    return int(_settings().get("max_log", 10000))


def set_max_log(n: int) -> None:
    _update(max_log=int(n))


def get_theme() -> str:
    v = str(_settings().get("theme", "system"))
    return v if v in ("light", "dark", "system") else "system"


def set_theme(v: str) -> None:
    _update(theme=v)


def get_language() -> str:
    v = str(_settings().get("language", "zh-CN"))
    return v if v in ("zh-CN", "en") else "zh-CN"


def set_language(v: str) -> None:
    _update(language=v)


def get_password() -> str:
    return str(_settings().get("password", ""))


def get_mcp_auth() -> str:
    """MCP 鉴权开关：'off'（默认）/ 'on'（需 Bearer）。"""
    return str(_settings().get("mcp_auth", "off"))


def set_mcp_auth(v: str) -> None:
    _update(mcp_auth=v if v in ("off", "on") else "off")


def set_password(v: str) -> None:
    _update(password=str(v))


def get_ip_whitelist() -> list[str]:
    return [x.strip() for x in str(_settings().get("ip_whitelist", "")).split(",") if x.strip()]


def set_ip_whitelist(v: str) -> None:
    _update(ip_whitelist=str(v))


def profile_dir() -> Path:
    """唯一 profile 目录（Chrome 直接跑这里，登录态也存这里；切换浏览器互不影响）。

    没有种子/工作副本/软链——那套已彻底废弃删除。
    """
    name = get_browser()
    return PROFILES_DIR / ("chromium" if name == "chromium" else name)


def _tmpfs_ok(min_mb: int = 1024) -> bool:
    """/dev/shm 是可用且够大的 tmpfs？"""
    try:
        shm = Path("/dev/shm")
        if not (shm.is_dir() and os.access(shm, os.W_OK)):
            return False
        st = os.statvfs(shm)
        return st.f_blocks * st.f_frsize >= min_mb * 1024 * 1024
    except OSError:
        return False


def cache_dir() -> Path:
    """独立缓存目录（--disk-cache-dir 的目标）。**后台可配，非黑盒**。

    **为什么独立**（2026-12-17 实测）：Chrome 的 HTTP Cache + Code Cache 默认写在
    profile 里且无上限 → 实测涨到 451M（259M+192M）。用官方参数 --disk-cache-dir
    把它们**物理移出登录态 profile**——不是删，是让它们写不到 profile。

    位置由 Settings.cache_dir_mode 决定（管理台可改）：
    - auto   ：tmpfs(/dev/shm)可用就用（写内存不写磁盘、重启自清），否则磁盘
    - tmpfs  ：强制 /dev/shm（不可用则报错，不静默回退）
    - disk   ：data/profiles/cache/（gitignored，不污染登录态 profile）
    - custom ：cache_dir_custom 绝对路径（环境变量 AIWEB2MCP_CACHE_DIR 仍优先）
    """
    override = os.environ.get("AIWEB2MCP_CACHE_DIR") or ""
    if override:
        return Path(override).expanduser()
    mode = _settings().get("cache_dir_mode", "auto")
    if mode == "tmpfs":
        if not _tmpfs_ok():
            raise RuntimeError("cache_dir_mode=tmpfs 但 /dev/shm 不可用或 <1G——请改用 auto/disk/custom")
        return Path("/dev/shm") / "aiweb2mcp-cache"
    if mode == "custom":
        custom = str(_settings().get("cache_dir_custom", "") or "")
        if not custom:
            raise RuntimeError("cache_dir_mode=custom 但 cache_dir_custom 为空——请填绝对路径或改用 auto")
        return Path(custom).expanduser()
    if mode == "disk":
        return PROFILES_DIR / "cache"
    # auto：tmpfs 优先，否则磁盘
    if _tmpfs_ok():
        return Path("/dev/shm") / "aiweb2mcp-cache"
    return PROFILES_DIR / "cache"


def get_disk_cache_size_mb() -> int:
    """--disk-cache-size 上限（MB）。0=不限制。默认 64。"""
    return max(0, int(_settings().get("disk_cache_size_mb", 64)))


def set_disk_cache_size_mb(mb: int) -> None:
    _update(disk_cache_size_mb=int(max(0, mb)))


def get_cache_dir_mode() -> str:
    return str(_settings().get("cache_dir_mode", "auto"))


def set_cache_dir_mode(mode: str) -> None:
    if mode not in ("auto", "tmpfs", "disk", "custom"):
        raise ValueError(f"cache_dir_mode 必须是 auto/tmpfs/disk/custom，收到 {mode!r}")
    _update(cache_dir_mode=mode)


def get_cache_dir_custom() -> str:
    return str(_settings().get("cache_dir_custom", "") or "")


def set_cache_dir_custom(path: str) -> None:
    _update(cache_dir_custom=str(path or ""))
