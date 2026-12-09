from app.textutil import count_hanzi, estimate_tokens, first_heading, strip_markdown_emphasis


def test_strip_markdown_emphasis_keeps_words():
    assert strip_markdown_emphasis("只有一句：**那一刻他没有说谎。**\n") == "只有一句：那一刻他没有说谎。\n"
    assert strip_markdown_emphasis("不是戴，是**陷**。") == "不是戴，是陷。"
    assert strip_markdown_emphasis("**嗒。**\n\n下一段") == "嗒。\n\n下一段"
    assert strip_markdown_emphasis("没有标记") == "没有标记"
    assert strip_markdown_emphasis("") == ""


def test_strip_markdown_list_dashes_and_rules():
    leaked = "- 原创成年角色，所有出场人物年龄均在 18 岁或以上。\n接着是正文。\n"
    assert strip_markdown_emphasis(leaked) == "原创成年角色，所有出场人物年龄均在 18 岁或以上。\n接着是正文。\n"
    assert "——" in strip_markdown_emphasis("他停住——然后继续走。")
    assert strip_markdown_emphasis("上一段\n---\n下一段") == "上一段\n\n下一段"


def test_count_hanzi_only_cjk_unified():
    assert count_hanzi("") == 0
    assert count_hanzi(None) == 0  # type: ignore[arg-type]
    assert count_hanzi("Hello 世界 123") == 2
    assert count_hanzi("只写汉字。Punctuation and ABC don't count.") == 4
    # Hiragana / punctuation should not be counted.
    assert count_hanzi("こんにちは。") == 0


def test_estimate_tokens_positive():
    assert estimate_tokens("这是一段中文") > 0
    assert estimate_tokens("") == 0


def test_first_heading():
    assert first_heading("# 《书名》\n\n正文") == "《书名》"
    assert first_heading("   \n第一章 开始") == "第一章 开始"
    assert first_heading("") == ""
