import pytest

from kbqa.tokenizer import SearchTokenizer, tokenize


def test_chinese_search_mode_emits_subwords_and_full_word(monkeypatch):
    monkeypatch.setattr("kbqa.tokenizer.CHINESE_SEGMENTATION_MODE", "search")
    assert SearchTokenizer().tokenize("有限公司") == ["有限", "公司", "有限公司"]


def test_english_keeps_normalization_and_whitespace_tokenization():
    assert tokenize(" Ｂｅｅｆ POKE,\tS02 ") == ["beef", "poke,", "s02"]


@pytest.mark.parametrize(("mode", "chinese_words"), [
    ("search", ["有限", "公司", "有限公司"]),
    ("accurate", ["有限公司"]),
])
def test_mixed_text_routes_only_han_spans_to_chinese_analyzer(monkeypatch, mode, chinese_words):
    monkeypatch.setattr("kbqa.tokenizer.CHINESE_SEGMENTATION_MODE", mode)
    assert SearchTokenizer().tokenize("有限公司POKE, S02") == [*chinese_words, "poke,", "s02"]
