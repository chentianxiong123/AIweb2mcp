"""MCP 阶段上传拦截（core/upload_policy）：按平台性质先验，错误上传不进浏览器。

纯校验无 IO：用真实 platforms_data.json 的 metaso/sensetime 配置（只读加载，
不写盘），覆盖：
- 商汤：文档直传（.txt 口）放行、图片原名放行、文档+图片混发拦截、图片塞 files 拦截
- 秘塔：无文档口 → files/file(.txt/.pdf) 拦截；图片后缀放行；文档后缀走 images 拦截
- image_payloads：原名/mime/解码失败明确报错
"""
from __future__ import annotations

import base64

import pytest

from core.config import load_providers
from core.driver import UploadError
from core.upload_policy import image_payloads, validate_uploads

_PROVS = load_providers()


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


# ---------------------------------------------------------------- 商汤

def test_sensetime_files_txt_ok():
    p = _PROVS["sensetime"]
    assert validate_uploads("sensetime", p, files=[{"name": "a/b.py", "b64": _b64(b"x")}]) == ""


def test_sensetime_images_ok():
    p = _PROVS["sensetime"]
    assert validate_uploads("sensetime", p, images=[{"name": "x.png", "b64": _b64(b"x")}]) == ""


def test_sensetime_mixed_rejected():
    p = _PROVS["sensetime"]
    why = validate_uploads(
        "sensetime", p,
        files=[{"name": "a.py", "b64": _b64(b"x")}],
        images=[{"name": "x.png", "b64": _b64(b"x")}],
    )
    assert "混发" in why


def test_sensetime_image_in_files_rejected():
    p = _PROVS["sensetime"]
    why = validate_uploads("sensetime", p, files=[{"name": "pic.png", "b64": _b64(b"x")}])
    assert "images" in why


def test_sensetime_file_doc_suffix_missing_rejected():
    p = _PROVS["sensetime"]
    why = validate_uploads("sensetime", p, file="/tmp/a.py")
    assert why and "files" in why


def test_sensetime_file_image_suffix_rejected():
    p = _PROVS["sensetime"]
    why = validate_uploads("sensetime", p, file="/tmp/pic.jpg")
    assert "images" in why


# ---------------------------------------------------------------- 秘塔

def test_metaso_no_doc_port_files_rejected():
    p = _PROVS["metaso"]
    why = validate_uploads("metaso", p, files=[{"name": "a.py", "b64": _b64(b"x")}])
    assert "不支持文档直传" in why


def test_metaso_file_txt_rejected():
    p = _PROVS["metaso"]
    why = validate_uploads("metaso", p, file="/tmp/a.txt")
    assert why  # 无文档口，.txt 不在 doc accept（空）


def test_metaso_image_disabled():
    # 秘塔图片已禁用（2026-12-15 实测无稳定入口）：白名单为空 → 一律拦截
    p = _PROVS["metaso"]
    why = validate_uploads("metaso", p, images=[{"name": "x.jpg", "b64": _b64(b"x")}])
    assert "已禁用" in why


def test_metaso_doc_suffix_in_images_rejected():
    # 文档后缀走 images：图片禁用同样先拦（禁用优先于后缀判定）
    p = _PROVS["metaso"]
    why = validate_uploads("metaso", p, images=[{"name": "a.txt", "b64": _b64(b"x")}])
    assert why  # 已禁用拦截


def test_no_upload_ok():
    p = _PROVS["sensetime"]
    assert validate_uploads("sensetime", p) == ""


# ---------------------------------------------------------------- image_payloads

def test_image_payloads_name_and_mime():
    ps = image_payloads([
        {"name": "shots/view.png", "b64": _b64(b"\x89PNG")},
        {"name": "a.jpg", "b64": _b64(b"\xff\xd8")},
    ])
    assert ps[0]["name"] == "view.png"  # 只取 basename
    assert ps[0]["mimeType"] == "image/png"
    assert ps[1]["mimeType"] == "image/jpeg"
    assert ps[0]["buffer"] == b"\x89PNG"


def test_image_payloads_bad_b64_raises():
    with pytest.raises(UploadError):
        image_payloads([{"name": "x.png", "b64": "not-b64!!!"}])


def test_image_payloads_empty_name_raises():
    with pytest.raises(UploadError):
        image_payloads([{"name": "", "b64": _b64(b"x")}])
