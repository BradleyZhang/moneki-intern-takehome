import json

import pytest

from kbqa.docfacts import DocFacts
from kbqa.index import load_index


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
