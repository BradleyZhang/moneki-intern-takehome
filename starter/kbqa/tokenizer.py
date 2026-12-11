"""分词。"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from functools import partial
from io import BytesIO

import jieba

#: 在这里切换中文分词模式：search（搜索）、accurate（精确）、full（全模式）。
CHINESE_SEGMENTATION_MODE = "accurate"

#: 分词规则或模式变了，索引缓存必须失效。
TOKENIZER_VERSION = f"tokenizer-4-{CHINESE_SEGMENTATION_MODE}"

_HAN_CHARS = r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]"
_HAN_SPAN = re.compile(f"({_HAN_CHARS}+)")

#: 中文里几乎不携带信息的字。只用在“查询覆盖率”上，索引照常保留全部词。
STOP_CHARS = frozenset("的了吗呢是在有和与及或就都也还把被给对从向于个些这那哪什么怎样如何多少几请帮我你他它可以能要想会一下少吧啊呀们么样过得着为所")
STOP_WORDS = frozenset("the a an of to in is are and or for on at it this that how what".split())


def normalise(text: str) -> str:
    """全角转半角、统一大小写，比较与分词都走这一层。"""
    return unicodedata.normalize("NFKC", text or "").lower()


def is_han_word(word: str) -> bool:
    return _HAN_SPAN.fullmatch(word) is not None


def chinese_userdict(words: Iterable[str]) -> bytes:
    """生成 UTF-8 Jieba 用户词典，每行一个纯中文词。"""
    chinese_words = {word for word in words if is_han_word(word)}
    return "".join(f"{word}\n" for word in sorted(chinese_words)).encode("utf-8")


class SearchTokenizer:
    def __init__(self, userdict: bytes = b"") -> None:
        analyzer = jieba.Tokenizer() if userdict else jieba
        if userdict:
            analyzer.load_userdict(BytesIO(userdict))

        self._analyze_chinese = {
            "search": analyzer.cut_for_search,
            "accurate": analyzer.cut,
            "full": partial(analyzer.cut, cut_all=True),
        }[CHINESE_SEGMENTATION_MODE]

    def tokenize(self, text: str) -> list[str]:
        """汉字片段使用选定的中文分词模式，其余沿用空白切词。"""
        tokens = []
        for field in normalise(text).split():
            parts = _HAN_SPAN.split(field)
            if len(parts) == 1:
                tokens.append(field)
                continue
            for position, part in enumerate(parts):
                if position % 2 == 1:
                    tokens.extend(self._analyze_chinese(part))
                elif any(char.isalnum() for char in part):
                    tokens.append(part)
        return tokens

    def content_tokens(self, text: str) -> list[str]:
        """去掉虚词之后的查询词，用来算“这个问题被文档覆盖了多少”。"""
        kept = []
        for token in self.tokenize(text):
            if token in STOP_WORDS:
                continue
            if all(char in STOP_CHARS for char in token):
                continue
            kept.append(token)
        return kept


DEFAULT_TOKENIZER = SearchTokenizer()
tokenize = DEFAULT_TOKENIZER.tokenize
content_tokens = DEFAULT_TOKENIZER.content_tokens
