import json

import pytest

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


@pytest.mark.parametrize(
    ("suffix", "body"),
    [
        ("txt", "门店通知\n\n周末营业时间延长。"),
        ("html", "<html><head><title>门店通知</title></head>"
         "<body><p>周末营业时间延长。</p></body></html>"),
    ],
    ids=["plain-text", "html"],
)
def test_index_includes_numbered_non_markdown_documents(tmp_path, suffix, body):
    kb_dir = tmp_path / "knowledge_base"
    folder = kb_dir / "notices"
    folder.mkdir(parents=True)
    document = folder / f"KB-100_notice.{suffix}"
    document.write_text(body, encoding="utf-8")
    index_path = tmp_path / ".cache" / "index.json"

    load_index(kb_dir, index_path)

    payload = json.loads(index_path.read_text(encoding="utf-8"))
    assert "KB-100" in payload["docs"]
    assert payload["docs"]["KB-100"]["format"] == suffix
    assert any(
        chunk["doc_id"] == "KB-100" and "周末营业时间延长。" in chunk["source_text"]
        for chunk in payload["chunks"]
    )
