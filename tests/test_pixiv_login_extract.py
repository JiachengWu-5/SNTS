"""Local tests for Pixiv empty-body → login and content cleaning."""

from __future__ import annotations

import app.webbook as webbook
from app.pixiv_auth import (
    PixivLoginRequiredError,
    _body_has_real_user,
    _cookie_list_has_logged_in_user,
    _phpsessid_is_logged_in_shape,
    _response_has_real_user,
)


def test_clean_pixiv_content_keeps_normal_text():
    parts = webbook.clean_pixiv_content("第一段。\n\n第二段。")
    assert len(parts) == 2


def test_clean_pixiv_content_salvages_over_tagged_text():
    raw = "正文句子。[pixivimage:1]"
    parts = webbook.clean_pixiv_content(raw)
    assert parts
    assert "正文句子" in parts[0]


def test_pixiv_login_required_error_code():
    err = PixivLoginRequiredError(url="https://www.pixiv.net/novel/show.php?id=1")
    assert err.code == "pixiv_login_required"
    assert "登录" in str(err)


def test_guest_phpsessid_not_treated_as_login():
    assert _phpsessid_is_logged_in_shape("abcdefghijklmnopqrstuvwxyz123456") is False
    assert _phpsessid_is_logged_in_shape("") is False
    assert _cookie_list_has_logged_in_user([
        {"name": "PHPSESSID", "value": "abcdefghijklmnopqrstuvwxyz123456", "domain": ".pixiv.net"}
    ]) is False


def test_logged_in_phpsessid_shape_accepted():
    assert _phpsessid_is_logged_in_shape("12345678_abcdefABCDEF0123456789") is True
    assert _cookie_list_has_logged_in_user([
        {"name": "PHPSESSID", "value": "12345678_abcdefABCDEF0123456789", "domain": ".pixiv.net"}
    ]) is True


def test_body_requires_real_numeric_user_id():
    assert _body_has_real_user(None) is False
    assert _body_has_real_user({}) is False
    assert _body_has_real_user({"userId": "0"}) is False
    assert _body_has_real_user({"userId": "12345"}) is True


def test_response_reads_userdata_id_new_shape():
    ok, length = _response_has_real_user({"error": False, "body": None, "userData": {"id": "12345678", "name": "x"}})
    assert ok is True
    assert length == 8
    ok2, _ = _response_has_real_user({"error": False, "body": None, "userData": {}})
    assert ok2 is False
