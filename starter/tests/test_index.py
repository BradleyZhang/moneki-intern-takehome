import json
from datetime import date

import pytest

from kbqa.aliases import AliasTable
from kbqa.docfacts import DocFacts
from kbqa.index import build_index, content_key, load_index
from kbqa.retriever import Retriever
from kbqa.tokenizer import SearchTokenizer, tokenize


def test_retrieve_salmon_incident_from_chinese_short_name(tmp_path, monkeypatch):
    monkeypatch.setattr("kbqa.tokenizer.CHINESE_SEGMENTATION_MODE", "accurate")
    (tmp_path / "KB-003_aliases.md").write_text(
        "# 商品与门店别名\n\n"
        "| 数据库写法 | 常见别名 |\n"
        "| --- | --- |\n"
        "| 三文鱼poke | 鲑鱼波奇饭、Salmon Poke |\n"
        "| Makai Poke | 麦凯波奇 |\n",
        encoding="utf-8",
    )
    (tmp_path / "KB-022_supplier_email.txt").write_text(
        "Subject: Salmon supply interruption\n\n"
        "We will issue a credit note of CNY 8,600 for the interrupted delivery.\n",
        encoding="utf-8",
    )
    index = build_index(tmp_path)
    retriever = Retriever(index, date(2026, 9, 1))

    result = retriever.search("三文鱼那次断供供应商赔了多少钱", top_k=5)

    assert "Salmon Poke" in result.expansions
    assert "KB-022" in {hit.doc_id for hit in result.ranked}
    assert index.aliases.mentions("Makai Poke 三文鱼那次断供", index.tokenizer) == [
        "Makai Poke", "三文鱼poke",
    ]


def test_partial_alias_requires_unique_chinese_word(monkeypatch):
    monkeypatch.setattr("kbqa.tokenizer.CHINESE_SEGMENTATION_MODE", "accurate")
    tokenizer = SearchTokenizer()
    aliases = AliasTable(canonical_of={
        "北海道ramen": "北海道拉面",
        "北海道noodles": "北海道拉面",
        "北海道poke": "北海道波奇饭",
        "三文鱼poke": "三文鱼poke",
        "三文鱼salad": "三文鱼poke",
    })

    assert aliases.mentions("北海道", tokenizer) == []
    assert aliases.mentions("北海道ramen", tokenizer) == ["北海道拉面"]
    assert aliases.mentions("poke", tokenizer) == []
    assert aliases.mentions("三文鱼", tokenizer) == ["三文鱼poke"]


def test_index_loads_chinese_alias_dictionary_on_build_and_cache_hit(tmp_path, monkeypatch):
    kb_dir = tmp_path / "knowledge_base"
    kb_dir.mkdir()
    (kb_dir / "KB-003_aliases.md").write_text(
        "# 商品别名\n\n"
        "| 数据库写法 | 常见别名 |\n"
        "| --- | --- |\n"
        "| 牛肉poke | 牛肉波奇饭、Beef Poke、牛肉波奇饭 |\n"
        "| 味增拉面 | 味噌拉面、Miso Ramen |\n",
        encoding="utf-8",
    )
    (kb_dir / "KB-100_notice.md").write_text(
        "# 今日菜单\n\n今天供应牛肉波奇饭。\n", encoding="utf-8"
    )
    cache = kb_dir / ".cache" / "index.json"
    userdict = cache.with_name("userdict.txt")
    query = "今天供应牛肉波奇饭。"
    today = date(2026, 9, 1)
    expected = "味噌拉面\n味增拉面\n牛肉波奇饭\n"
    initial = load_index(kb_dir, cache)
    assert "牛肉波奇饭" in Retriever(initial, today).search(query).terms
    assert any(
        initial.chunks[posting.chunk_index].doc_id == "KB-100"
        for posting in initial.postings["牛肉波奇饭"]
    )
    assert userdict.read_text(encoding="utf-8") == expected
    assert "牛肉波奇饭" not in tokenize(query)

    def fail_to_read_documents(_kb_dir):
        pytest.fail("有效索引应从缓存恢复")

    monkeypatch.setattr("kbqa.index.load_knowledge_base", fail_to_read_documents)
    cached = load_index(kb_dir, cache)
    assert "牛肉波奇饭" in Retriever(cached, today).search(query).terms
    assert cached.postings == initial.postings

    userdict.unlink()
    repaired = load_index(kb_dir, cache)
    assert repaired.postings == initial.postings
    assert userdict.read_text(encoding="utf-8") == expected


def test_index_uses_filename_id_when_front_matter_conflicts(tmp_path):
    document = tmp_path / "KB-100.md"
    query = "qzvxjkwpmrthnbydfsglckvqzpxmwrjths"
    document.write_text(
        f"---\ndoc_id: KB-111\ntitle: 指标口径手册 v3\n---\n\n{query}\n",
        encoding="utf-8",
    )
    cache = tmp_path / ".cache" / "index.json"
    load_index(tmp_path, cache)
    index = load_index(tmp_path, cache)

    hit, = Retriever(index, date(2026, 9, 1)).search(query, top_k=1).ranked
    assert (hit.doc_id, hit.chunk_id) == ("KB-100", "KB-100#1")
    assert set(index.docs_meta) == set(index.texts) == {"KB-100"}
    assert index.docs_meta["KB-100"]["doc_id"] == "KB-100"


def test_index_persists_front_matter_id_conflict_warning(tmp_path):
    (tmp_path / "KB-100.md").write_text("---\ndoc_id: KB-111\n---\n\n正文", encoding="utf-8")
    (tmp_path / "README.md").write_text("---\ndoc_id: KB-200\n---\n\n说明", encoding="utf-8")
    cache = tmp_path / ".cache" / "index.json"

    initial = load_index(tmp_path, cache)
    cached = load_index(tmp_path, cache)

    assert set(initial.docs_meta) == {"KB-100"}
    assert initial.warnings == cached.warnings == [
        "文件头 doc_id 与文件名编号不一致：KB-100.md 声明 KB-111，使用 KB-100",
        "跳过没有 KB 编号的文件：README.md",
    ]


def test_index_rebuilds_bm25_5_cache(tmp_path):
    (tmp_path / "KB-100.md").write_text("---\ndoc_id: KB-111\n---\n\n正文", encoding="utf-8")
    cache = tmp_path / "index.json"
    # Keep the key current to exercise the version check independently.
    legacy = {"version": "bm25-5", "key": content_key(tmp_path), "docs": {}, "chunks": []}
    cache.write_text(json.dumps(legacy), encoding="utf-8")

    index = load_index(tmp_path, cache)

    assert set(index.docs_meta) == {"KB-100"}
    assert json.loads(cache.read_text(encoding="utf-8"))["version"] != "bm25-5"


def test_cached_index_tracks_knowledge_base_changes(tmp_path):
    kb_dir = tmp_path / "knowledge_base"
    kb_dir.mkdir()
    (kb_dir / "KB-001_existing.md").write_text("# Existing\n\nBaseline.", encoding="utf-8")
    index_path = tmp_path / ".cache" / "index.json"
    initial = load_index(kb_dir, index_path)

    document = kb_dir / "KB-100_tmp.md"
    document.write_text("# New\n\nFirst version.", encoding="utf-8")
    added = load_index(kb_dir, index_path)
    assert added.key != initial.key
    assert added.docs_meta["KB-100"]["filename"] == document.name

    document.write_text("# New\n\nOther version.", encoding="utf-8")
    edited = load_index(kb_dir, index_path)
    assert edited.key != added.key
    assert "Other version." in edited.texts["KB-100"]

    renamed = document.with_name("KB-100_renamed.md")
    document.rename(renamed)
    after_rename = load_index(kb_dir, index_path)
    assert after_rename.key != edited.key
    assert after_rename.docs_meta["KB-100"]["filename"] == renamed.name

    renamed.unlink()
    removed = load_index(kb_dir, index_path)
    assert removed.key == initial.key
    assert set(removed.docs_meta) == {"KB-001"}
    assert json.loads(index_path.read_text(encoding="utf-8"))["docs"] == removed.docs_meta


@pytest.mark.parametrize("suffix", ["md", "txt", "html"])
def test_index_preserves_all_chunks_across_formats(tmp_path, suffix):
    kb_dir = tmp_path / "knowledge_base"
    folder = kb_dir / "notices"
    folder.mkdir(parents=True)
    document = folder / f"KB-100_notice.{suffix}"
    first = "周末营业时间延长。" * 30
    second = "工作日营业时间照常。" * 30
    if suffix == "html":
        body = f"<head><title>门店通知</title></head><body><p>{first}</p><p>{second}</p></body>"
    else:
        body = f"门店通知\n\n{first}\n\n{second}"
    document.write_text(body, encoding="utf-8")
    index_path = tmp_path / ".cache" / "index.json"

    load_index(kb_dir, index_path)
    index = load_index(kb_dir, index_path)

    assert index.docs_meta["KB-100"]["format"] == suffix
    chunks = index.chunks_of("KB-100")
    assert [chunk.chunk_id for chunk in chunks] == ["KB-100#1", "KB-100#2"]
    assert first in chunks[0].source_text
    assert second in chunks[1].source_text


def test_html_faq_preserves_question_boundaries_after_cache_reload(tmp_path):
    document = tmp_path / "KB-100_faq.html"
    document.write_text(
        '<head><title>门店 FAQ</title></head><body><header>网站页眉</header><main>'
        '<h1>常见问题</h1><div><h2>怎么开发票？</h2>'
        '<p>请在小程序<strong>开具电子发票</strong>。</p></div>'
        '<div><h2>可以预订吗？</h2><p>聚餐可以电话预订。</p></div>'
        '<p hidden>内部占位文字</p></main></body>',
        encoding="utf-8",
    )
    cache = tmp_path / ".cache" / "index.json"
    load_index(tmp_path, cache)
    index = load_index(tmp_path, cache)

    chunks = index.chunks_of("KB-100")
    invoice = next((chunk for chunk in chunks if chunk.heading.endswith(" > 怎么开发票？")), None)
    booking = next((chunk for chunk in chunks if chunk.heading.endswith(" > 可以预订吗？")), None)
    assert invoice is not None
    assert booking is not None
    assert "开具电子发票" in invoice.text
    assert "电话预订" in booking.text
    assert "电话预订" not in invoice.text
    assert "网站页眉" not in index.texts["KB-100"]
    assert "内部占位文字" not in index.texts["KB-100"]
    quote = "请在小程序开具电子发票。"
    assert DocFacts(index).cite("KB-100", quote) == {"doc_id": "KB-100", "quote": quote}


def test_html_table_preserves_column_labels_and_cites_visible_row(tmp_path):
    document = tmp_path / "KB-100_table.html"
    document.write_text(
        "<body><h1>办理时限</h1><table><tr><th>项目</th><th>时限</th></tr>"
        "<tr><td>发票</td><td>24 小时</td></tr></table></body>",
        encoding="utf-8",
    )
    index = load_index(tmp_path, tmp_path / ".cache" / "index.json")
    facts = DocFacts(index)
    rows = [unit for unit in facts.units("KB-100") if unit.kind == "table"]
    assert len(rows) == 1
    row = rows[0]
    assert row.header == ["项目", "时限"]
    assert facts.render("KB-100", row.text) == "发票：时限 24 小时。"
    assert facts.cite("KB-100", row.text) == {"doc_id": "KB-100", "quote": "发票 24 小时"}
