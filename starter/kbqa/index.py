"""纯 Python 的 BM25 索引，带一个磁盘缓存。"""

from __future__ import annotations

import hashlib
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Optional

from .aliases import AliasTable, build_alias_table
from .chunker import CHUNKER_VERSION, Chunk, chunk_documents
from .loader import USERDICT_FILENAME, Document, knowledge_base_paths, load_knowledge_base
from .tokenizer import TOKENIZER_VERSION, SearchTokenizer, chinese_userdict

INDEX_VERSION = "bm25-6"
K1 = 1.5
B = 0.75


def _sync_userdict(path: Path, expected: bytes) -> bytes:
    """读出与当前别名表一致的词典，必要时重新生成。"""
    try:
        existing = path.read_bytes()
        if existing == expected:
            return existing
    except FileNotFoundError:
        pass

    path.parent.mkdir(parents=True, exist_ok=True)
    handle = NamedTemporaryFile(dir=path.parent, delete=False)
    staged = Path(handle.name)
    try:
        with handle:
            handle.write(expected)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)
    return expected


def content_key(kb_dir: Path) -> str:
    """索引版本、候选文件的相对路径和内容共同决定缓存键。"""
    digest = hashlib.sha256()
    digest.update(("%s|%s|%s\n" % (INDEX_VERSION, CHUNKER_VERSION, TOKENIZER_VERSION)).encode())
    if not kb_dir.exists():
        digest.update(f"missing:{kb_dir}".encode("utf-8", errors="surrogateescape"))
    else:
        digest.update(b"present\0")
        for path in knowledge_base_paths(kb_dir):
            relative_path = path.relative_to(kb_dir).as_posix()
            digest.update(relative_path.encode("utf-8", errors="surrogateescape"))
            digest.update(b"\0")
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


@dataclass
class Posting:
    chunk_index: int
    freq: int


class BM25Index:
    """只依赖标准库的 BM25，几十篇文档够快了。"""

    def __init__(
        self,
        chunks: list[Chunk],
        docs_meta: dict[str, dict],
        aliases: AliasTable,
        key: str,
        warnings: Optional[list[str]] = None,
        texts: Optional[dict[str, str]] = None,
        *,
        userdict_path: Optional[Path] = None,
    ) -> None:
        self.chunks = chunks
        self.docs_meta = docs_meta
        #: doc_id -> 文档可见正文全文。引用要逐字核对，必须留着原文。
        self.texts = texts or {}
        self.aliases = aliases
        userdict = chinese_userdict(aliases.canonical_of)
        if userdict_path is not None:
            userdict = _sync_userdict(userdict_path, userdict)
        self.tokenizer = SearchTokenizer(userdict)
        self.key = key
        self.warnings = warnings or []
        self.doc_freq: dict[str, int] = {}
        self.postings: dict[str, list[Posting]] = {}
        self.lengths: list[int] = []
        self._build()

    def _tokens_of(self, chunk: Chunk) -> list[str]:
        """入库前做一次别名归一：英文邮件里的 Salmon 也带上“三文鱼poke”的词。

        两边都归一到数据库的写法，中文问句才有机会命中英文文档。
        """
        tokens = self.tokenizer.tokenize(chunk.text)
        lowered = chunk.text.lower()
        for canonical in self.aliases.strict_mentions(chunk.text):
            if canonical.lower() not in lowered:
                tokens.extend(self.tokenizer.tokenize(canonical))
        return tokens

    def _build(self) -> None:
        for position, chunk in enumerate(self.chunks):
            counts = Counter(self._tokens_of(chunk))
            self.lengths.append(sum(counts.values()) or 1)
            for term, freq in counts.items():
                self.postings.setdefault(term, []).append(Posting(position, freq))
                self.doc_freq[term] = self.doc_freq.get(term, 0) + 1
        self.avg_length = (sum(self.lengths) / len(self.lengths)) if self.lengths else 1.0

    # -- 检索 -------------------------------------------------------------------

    def idf(self, term: str) -> float:
        n = len(self.chunks)
        df = self.doc_freq.get(term, 0)
        if df == 0:
            return 0.0
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def score_terms(
        self,
        weights: dict[str, float],
        allowed: Optional[set[int]] = None,
        *,
        contributions: Optional[dict[int, list[tuple[str, float]]]] = None,
    ) -> dict[int, float]:
        """返回 {块下标: 分数}。`allowed` 是元数据过滤之后还留在场上的块。"""
        scores: dict[int, float] = {}
        for term, weight in weights.items():
            idf = self.idf(term)
            if idf <= 0:
                continue
            for posting in self.postings.get(term, ()):
                if allowed is not None and posting.chunk_index not in allowed:
                    continue
                length = self.lengths[posting.chunk_index]
                tf = posting.freq
                part = idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / self.avg_length))
                contribution = part * weight
                position = posting.chunk_index
                scores[position] = scores.get(position, 0.0) + contribution
                if contributions is not None:
                    contributions.setdefault(position, []).append((term, contribution))
        return scores

    @property
    def max_idf(self) -> float:
        return math.log(1 + (len(self.chunks) + 0.5) / 0.5)

    def _weight_of(self, term: str) -> float:
        """整个语料里都没有的词，权重按最大 IDF 算。

        这正是“知识库里根本没提过这件事”的信号：工资、天气这类问题的词
        在语料里一个都找不到，覆盖率会掉到很低，据此拒答而不是硬答。
        """
        return self.idf(term) if self.doc_freq.get(term) else self.max_idf

    def coverage(self, terms: list[str], chunk_index: int) -> float:
        """查询里有多少（按 IDF 加权的）词真的出现在这个块里。"""
        if not terms:
            return 0.0
        chunk_terms = set(self._tokens_of(self.chunks[chunk_index]))
        unique = set(terms)
        total = sum(self._weight_of(term) for term in unique) or 1.0
        hit = sum(self._weight_of(term) for term in unique if term in chunk_terms)
        return hit / total

    def chunks_of(self, doc_id: str) -> list[Chunk]:
        return [chunk for chunk in self.chunks if chunk.doc_id == doc_id]

    # -- 持久化 -----------------------------------------------------------------

    def to_json(self) -> dict:
        return {
            "key": self.key,
            "version": INDEX_VERSION,
            "docs": self.docs_meta,
            "aliases": self.aliases.to_json(),
            "warnings": self.warnings,
            "texts": self.texts,
            "chunks": [chunk.as_dict() for chunk in self.chunks],
        }

    @classmethod
    def from_json(
        cls, payload: dict, *, userdict_path: Optional[Path] = None
    ) -> "BM25Index":
        chunks = [Chunk(**item) for item in payload["chunks"]]
        return cls(
            chunks=chunks,
            docs_meta=payload["docs"],
            aliases=AliasTable.from_json(payload.get("aliases") or {}),
            key=payload.get("key", ""),
            warnings=payload.get("warnings") or [],
            texts=payload.get("texts") or {},
            userdict_path=userdict_path,
        )


def build_index(kb_dir: Path, *, userdict_path: Optional[Path] = None) -> BM25Index:
    key = content_key(kb_dir)
    documents, warnings = load_knowledge_base(kb_dir)
    chunks = chunk_documents(documents)
    docs_meta = {document.doc_id: document.meta() for document in documents}
    aliases = build_alias_table(documents)
    texts = {document.doc_id: document.text for document in documents}
    return BM25Index(chunks, docs_meta, aliases, key, warnings, texts, userdict_path=userdict_path)


def save_index(index: BM25Index, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(index.to_json(), handle, ensure_ascii=False)


def load_index(kb_dir: Path, path: Path, rebuild: bool = False) -> BM25Index:
    """缓存命中就直接用，内容对不上就重建。"""
    key = content_key(kb_dir)
    userdict_path = path.with_name(USERDICT_FILENAME)
    if not rebuild and path.exists():
        try:
            with path.open(encoding="utf-8") as handle:
                payload = json.load(handle)
            if payload.get("key") == key and payload.get("version") == INDEX_VERSION:
                return BM25Index.from_json(payload, userdict_path=userdict_path)
        except (ValueError, KeyError, TypeError):
            pass
    index = build_index(kb_dir, userdict_path=userdict_path)
    save_index(index, path)
    return index


def documents_of(index: BM25Index) -> list[Document]:  # pragma: no cover - 调试辅助
    return list(index.docs_meta.values())
