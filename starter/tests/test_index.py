import json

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
