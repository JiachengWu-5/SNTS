import json

import pytest

from app import books
from app.config import DEFAULT_SETTINGS


def test_create_and_roundtrip(article_root):
    created = books.create_book("试写本")
    assert created["name"] == "试写本"
    path = article_root / "试写本"
    assert (path / "思路.md").exists()
    assert (path / "大纲.md").exists()
    assert (path / "style").is_dir()
    assert (path / "chapters").is_dir()
    assert (path / "settings.json").exists()

    books.write_idea("试写本", "这是思路内容")
    books.write_outline("试写本", "# 《标题》\n\n故事线")
    books.write_chapter("试写本", "1", "第一章正文汉字")
    data = books.get_book("试写本")
    assert data["idea"] == "这是思路内容"
    assert data["idea_hanzi"] == 6
    assert data["outline_hanzi"] == 5
    assert data["chapters"][0]["id"] == "01"
    assert data["chapters"][0]["hanzi"] == 7

    listed = books.list_books()
    assert any(item["name"] == "试写本" for item in listed)


def test_reject_reserved_and_path_names(article_root):
    with pytest.raises(books.BookError):
        books.create_book("template")
    with pytest.raises(books.BookError):
        books.create_book("..")
    with pytest.raises(books.BookError):
        books.create_book("a/b")
    with pytest.raises(books.BookError):
        books.create_book("a\\b")
    with pytest.raises(books.BookError):
        books.get_book("不存在的书")


def test_add_chapter_slot_appends_outline(article_root):
    books.create_book("示例")
    books.write_outline("示例", "# 《示例》\n\n## 大纲\n")
    result = books.add_chapter_slot("示例", "出发")
    assert result["id"] == "01"
    outline = books.read_outline("示例")
    assert "第1章 出发" in outline
    assert (article_root / "示例" / "chapters" / "01.md").exists()
    second = books.add_chapter_slot("示例")
    assert second["id"] == "02"


def test_settings_merge_and_clamp(article_root):
    books.create_book("设定")
    saved = books.save_settings("设定", {"temperature": 9, "chapter_target_chars": 50, "enable_thinking": True})
    assert saved["temperature"] == 2.0
    assert saved["chapter_target_chars"] == 200
    assert saved["enable_thinking"] is True
    raw = json.loads((article_root / "设定" / "settings.json").read_text(encoding="utf-8"))
    assert "llm_url" in raw
    assert raw.get("selected_styles") or DEFAULT_SETTINGS["selected_styles"]


def test_template_dir_is_not_listed_as_book(article_root):
    books.create_book("正书")
    names = [item["name"] for item in books.list_books()]
    assert "template" not in names
    assert "正书" in names


def test_delete_book_removes_folder(article_root):
    books.create_book("对照本")
    books.write_chapter("对照本", "1", "第一章正文汉字若干")
    path = article_root / "对照本"
    assert path.is_dir()
    result = books.delete_book("对照本")
    assert result["ok"] is True
    assert result["name"] == "对照本"
    assert not path.exists()
    names = [item["name"] for item in books.list_books()]
    assert "对照本" not in names


def test_delete_book_missing_raises(article_root):
    with pytest.raises(books.BookError):
        books.delete_book("不存在的书")


def test_delete_book_rejects_reserved(article_root):
    with pytest.raises(books.BookError):
        books.delete_book("template")


def test_delete_book_leaves_other_books(article_root):
    books.create_book("甲")
    books.create_book("乙")
    books.delete_book("甲")
    assert not (article_root / "甲").exists()
    assert (article_root / "乙").is_dir()


def test_delete_book_api(article_root):
    from fastapi.testclient import TestClient
    from app.main import app

    books.create_book("待删")
    client = TestClient(app)
    response = client.delete("/api/books/待删")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert not (article_root / "待删").exists()
    missing = client.delete("/api/books/待删")
    assert missing.status_code == 400


def test_delete_book_api_blocked_while_generating(article_root):
    import asyncio

    from fastapi.testclient import TestClient
    from app.main import app, jobs

    books.create_book("忙书")
    books.create_book("闲书")
    jobs._cancel = asyncio.Event()
    jobs._book = "忙书"
    jobs._chapter = "01"
    try:
        client = TestClient(app)
        blocked = client.delete("/api/books/忙书")
        assert blocked.status_code == 400
        assert (article_root / "忙书").is_dir()
        allowed = client.delete("/api/books/闲书")
        assert allowed.status_code == 200
        assert not (article_root / "闲书").exists()
    finally:
        jobs._cancel = None
        jobs._book = None
        jobs._job_id = None
        jobs._chapter = None
