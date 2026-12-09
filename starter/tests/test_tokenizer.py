from kbqa.tokenizer import tokenize


def test_chinese_search_mode_emits_subwords_and_full_word():
    assert tokenize("有限公司") == ["有限", "公司", "有限公司"]


def test_english_keeps_normalization_and_whitespace_tokenization():
    assert tokenize(" Ｂｅｅｆ POKE,\tS02 ") == ["beef", "poke,", "s02"]


def test_mixed_text_routes_only_han_spans_to_chinese_analyzer():
    assert tokenize("有限公司POKE, S02") == ["有限", "公司", "有限公司", "poke,", "s02"]
