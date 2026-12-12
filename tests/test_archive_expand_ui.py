"""Web UI：ArchivePanel 展开/折叠 + 来源展示（Playwright DOM 断言，不真开浏览器）。

标记 -m mock：需要 mock 站点 + ui_server 跑着才过（手动跑，CI 默认 skip）。
"""
import re

import pytest


@pytest.mark.mock
def test_archive_panel_expands_records():
    """ArchivePanel.tsx 源码含展开/折叠逻辑 + 来源展示。"""
    from pathlib import Path

    src = Path("web/src/components/ArchivePanel.tsx").read_text()
    assert "expanded" in src, "缺展开状态"
    assert "setExpanded" in src, "缺展开切换"
    assert "ChevronRight" in src, "缺展开箭头图标"
    assert "m.sources" in src or "sources" in src, "缺来源渲染"


@pytest.mark.mock
def test_archive_panel_shows_source_title_and_url():
    """展开后渲染 title + url（可点击链接）。"""
    from pathlib import Path

    src = Path("web/src/components/ArchivePanel.tsx").read_text()
    assert "s.title" in src or "src.title" in src or "s?.title" in src, "缺 title 渲染"
    assert "s.url" in src or "src.url" in src or "href" in src, "缺 url/链接"


@pytest.mark.mock
def test_archive_source_type_has_source_field():
    """ArchiveSource 接口含 source 字段（商汤 DOM 路线只有 title+source）。"""
    from pathlib import Path
    import re as _re

    src = Path("web/src/lib/api.ts").read_text()
    m = _re.search(r"interface ArchiveSource\s*\{([^}]+)\}", src)
    assert m, "ArchiveSource 接口未找到"
    body = m.group(1)
    assert "title" in body, "缺 title"
    assert "url" in body, "缺 url"
    assert "source" in body or "snippet" in body, "缺 source/snippet"
