from app.generate import clip_idea_for_prompt, split_idea_conventions


SAMPLE = """主题与要求：
DID,连缚,口球,盲片

写作约定：
- 原创成年角色，所有出场人物年龄均在 18 岁或以上。
- 文风参考所选样本的语气与句式，情节与人物保持原创。
- 对于拘束具的描写详实且具体，束缚方式符合人体逻辑
- 对于装备口球的情况，无法出声；对于装备盲片的情况，暂时失去视觉；对于装备耳塞的情况，暂时失去听觉
- 双人的拘束是相互联系的，且数量相同，互相联动
- 描写极致的调教，控制高潮，做爱，足交，靴交，射鞋情节
- 双人连缚中要求，至少有一个部位通过拘束具，或者插入的形式相连，且此部位是最后才能解开的部分
- 有对于成人情色，高潮模样的极致描写

要求：
三个主角，男一女一女二，后面还有很长的人物与实验等级说明。
""" + ("后续说明汉字。" * 400) + """

章节：
第一章：开场
"""


def test_split_idea_conventions_keeps_full_rules():
    conventions, rest = split_idea_conventions(SAMPLE)
    assert "无法出声" in conventions
    assert "盲片" in conventions
    assert "最后才能解开" in conventions
    assert "高潮模样" in conventions
    assert "三个主角" in rest
    assert "写作约定" in conventions
    assert not conventions.startswith("主题")


def test_clip_idea_for_prompt_never_drops_conventions():
    conventions, _rest = split_idea_conventions(SAMPLE)
    clipped = clip_idea_for_prompt(SAMPLE)
    assert "无法出声" in conventions
    assert "无法出声" in clipped
    assert "最后才能解开" in clipped
    assert "足交" in clipped
    assert len(clipped) < len(SAMPLE)
