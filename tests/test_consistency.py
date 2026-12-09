from fastapi.testclient import TestClient

from app import books
from app.generate import (
    REVIEW_DUP_MAX_HITS,
    chapters_to_check,
    find_duplicate_paragraphs,
)
from app.main import ConsistencyIn, app


def test_consistency_body_allows_omitted_chapter():
    body = ConsistencyIn(enable_thinking=True, temperature=0.7)
    assert body.chapter in (None, "")


def test_consistency_body_still_accepts_chapter():
    body = ConsistencyIn(chapter="08", enable_thinking=True)
    assert body.chapter == "08"


def test_consistency_endpoint_without_chapter_is_not_422(article_root):
    books.create_book("试书")
    client = TestClient(app)
    response = client.post(
        "/api/books/试书/generate/consistency",
        json={"enable_thinking": True, "temperature": 0.7},
    )
    assert response.status_code != 422


def test_chapters_to_check_skips_empty_when_chapter_omitted(article_root):
    books.create_book("试书")
    books.write_chapter("试书", "01", "第一章正文汉字若干。\n")
    books.write_chapter("试书", "02", "")
    books.write_chapter("试书", "14", "结局甲正文汉字若干。\n")
    assert chapters_to_check("试书", None) == ["01", "14"]
    assert chapters_to_check("试书", "02") == ["02"]
    assert chapters_to_check("试书", "") == ["01", "14"]


def test_find_duplicate_paragraphs_within_and_across_chapters():
    repeated = "走廊尽头的铁门又关上了，滴水声一下一下敲着石阶。" * 4
    unique_a = "他第一次看见第三盏灯，齿轮改成了双向。" * 3
    unique_b = "水面忽然亮起来，有人在对岸轻轻咳了一声。" * 3
    hits = find_duplicate_paragraphs(
        [
            ("08", unique_a + "\n\n" + repeated),
            ("09", unique_b + "\n\n" + repeated),
        ]
    )
    assert hits
    joined = "\n".join(item["text"] for item in hits)
    assert "【重复】" in joined
    assert "08" in joined and "09" in joined


def test_find_duplicate_paragraphs_ignores_unique_text():
    hits = find_duplicate_paragraphs(
        [
            ("01", "清晨他把铁门关上，走廊里只剩下滴水声。" * 8),
            ("02", "水面下第三盏灯忽然亮起，机关改成了双向齿轮。" * 8),
        ]
    )
    assert hits == []


def test_find_duplicate_paragraphs_catches_near_copy_inside_chapter():
    a = "他把杯子放下，没有再说话，只听窗外的雨。" * 5
    b = "他把杯子放下，没有再说话，只听窗外的雨声。" * 5
    hits = find_duplicate_paragraphs([("03", a + "\n\n" + b)])
    assert any("【重复】" in item["text"] and "03" in item["text"] for item in hits)


def test_find_duplicate_paragraphs_caps_hits():
    para = "走廊尽头的铁门又关上了，滴水声一下一下敲着石阶。" * 4
    chapters = [(f"{i:02d}", para) for i in range(1, 16)]
    hits = find_duplicate_paragraphs(chapters)
    assert 0 < len(hits) <= REVIEW_DUP_MAX_HITS
    limited = find_duplicate_paragraphs(chapters, max_hits=3)
    assert len(limited) == 3
