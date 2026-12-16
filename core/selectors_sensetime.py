"""商汤（SenseTime）页面选择器的唯一定义（驱动层 + 归档层共用）。

规范：商汤 DOM 选择器只许在此增改；async_driver 与 archive 只引用本模块常量，
禁止再内联字符串字面量（同一概念出现两处 = 必漂移）。侧边栏选择器同属本文件
概念域，但其操作层在 core.sensetime_sidebar ——彼处常量为唯一定义，本文件
通过 re-export 统一对外，改名只改一处。

秘塔等平台的选择器走 platforms_data.json 配置（纯数据），不在本模块——
那是数据不是代码，两套边界不混。
"""

from __future__ import annotations

from core.sensetime_sidebar import (
    HIST_CONTENT,
    HIST_ICONS,
    HIST_ITEM,
)

__all__ = [
    "HIST_CONTENT",
    "HIST_ICONS",
    "HIST_ITEM",
    "USER_QUESTION",
    "MSG_CONTAINER",
    "MARKDOWN_TEXT",
    "THINKING_BODY",
    "THINKING_CONTAINER",
    "WEBSEARCH_BAR",
    "WEBSEARCH_REF",
    "UPLOAD_CHIP",
    "UPLOAD_CLOSE",
    "STOP_INDICATOR",
    "MODEL_TEXT",
    "FILEDISPLAY_CONTAINER",
]

# 消息区（用户问题 = 会话标题来源；助手含 MarkdownText）
USER_QUESTION = '[class*="PopUser_question-text"]'
MSG_CONTAINER = '[class*="content_msg-container"]'
MARKDOWN_TEXT = '[class*="MarkdownText"]'
THINKING_BODY = '[class*="Thinking_body"]'
THINKING_CONTAINER = '[class*="Thinking_container"]'

# 联网搜索来源条 / 引用浮层
WEBSEARCH_BAR = '[class*="chatContentWebSearch"]'
WEBSEARCH_REF = '[class*="reference-popover" i]'
REFERENCE_TITLE_MARK = "reference-popover-title"  # ref 条目内子元素标记（排除用，WEBSEARCH_REF 同源）

# 上传卡片（待发，在输入区）与关闭按钮
UPLOAD_CHIP = (
    '[class*="FileDisplay_container" i], [class*="file-item" i]'
    # 千问图片卡：fileListRow（缩略图+提示文案），文本非空（帮我分析一下图片内容）
    + ', [class*="fileListRow" i], [class*="fileWrap" i]'
)
UPLOAD_CLOSE = '[class*="FileDisplay_close" i], [class*="closeIcon" i]'
FILEDISPLAY_CONTAINER = '[class*="FileDisplay_container" i]'

# 生成中指示（Stop 遮罩出现 = 正在生成）
STOP_INDICATOR = '[class*="Stop_container"], [class*="Stop_mask"], [class*="stop-container" i], [class*="Stop_right"]'

# 顶部模型下拉当前值文本
MODEL_TEXT = '[class*="ModelSelector_text__"]'
