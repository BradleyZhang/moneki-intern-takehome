## BUG-001
### 现象 
尝试 /api/health 时发现 kb_docs 是 36 ,tree 了一下 kmowledge_base 总共36个文件，和 API_CONTRACT 不符。
看了一下 index.json docs 实际只有 25 个条目

### 假设
kb_docs 是直接统计 knowledge_base 中的文件数

### 验证
不 rebuil ，往 knowledge_base 中添加 tmp.txt 后直接重新请求，返回的 kb_docs 加一

### 根因
kbqa/service.py:70 kb_docs 直接统计 `kb_dir` 下文件数

### 修复	
commit 6754d75，改用 len(self.index.docs_meta) 统计当前索引。

### 回归测试
`test_api.py`新增 `test_health_counts_indexed_documents` 修复前报 `AssertionError: assert 2 == 1` 修复后通过

## BUG-002
### 现象
make rebuild 失效
修改 knowledge_base ，比如新增 KB-100_tmp.md 后 make rebuild 后 index.json 无变更。只有在删除 .cache/inex.json 后 make rebuild 才会变更

### 假设
可能不是所有 rebuild 都重建
```bash
$ make rebuild 
.venv/bin/python -m kbqa.rebuild
数据目录：/Users/zzj/code/moneki-intern-takehome/data
知识库目录：/Users/zzj/code/moneki-intern-takehome/knowledge_base
清洗完成：{"raw_rows": 18506, "removed": {"1_unparseable_date": 8, "2_empty_amount": 150, "3_qty_le_zero": 30, "4_store_not_in_stores": 10, "5_product_not_in_products": 40, "6_duplicate_row": 429, "note_unparseable_amount": 0}, "kept_rows": 17839, "kept_sales_rows": 17802, "kept_refund_rows": 37}
索引完成：25 篇文档，25 个片段，缓存键 8651fac326e2
告警：跳过没有 KB 编号的文件：README.md
```
显示缓存键，可能有缓存机制

### 验证
AI 排查 make rebuild 失效原因,发现 kbqa/index.py 的 `load_index()`  """缓存命中就直接用，内容对不上就重建。"""

### 根因
kbqa/index.py 的 `content_key()` 中缓冲键只取决于索引、切块和分词的版本号，无法感知 knowledge_base 目录下内容变化

### 修复
commit  3271bbe 。缓存键包含知识库文件的相对路径和内容。新增、修改、重命名或删除受支持的文件后会 make rebuild 会更新索引

### 回归测试
新增测试 `test_cached_index_tracks_knowledge_base_changes`。
修复前
```bash
    def test_cached_index_tracks_knowledge_base_changes(tmp_path):
        kb_dir = tmp_path / "knowledge_base"
        kb_dir.mkdir()
        (kb_dir / "KB-001_existing.md").write_text("# Existing\n\nBaseline.", encoding="utf-8")
        index_path = tmp_path / ".cache" / "index.json"
        initial = load_index(kb_dir, index_path)
    
        document = kb_dir / "KB-100_tmp.md"
        document.write_text("# New\n\nFirst version.", encoding="utf-8")
        added = load_index(kb_dir, index_path)
>       assert added.key != initial.key
E       AssertionError: assert '8651fac326e24579cc7211a1dba52144e93a5947868c193e0c8391dd25a0ca21' != '8651fac326e24579cc7211a1dba52144e93a5947868c193e0c8391dd25a0ca21'
E        +  where '8651fac326e24579cc7211a1dba52144e93a5947868c193e0c8391dd25a0ca21' = <kbqa.index.BM25Index object at 0x109bc2bd0>.key
E        +  and   '8651fac326e24579cc7211a1dba52144e93a5947868c193e0c8391dd25a0ca21' = <kbqa.index.BM25Index object at 0x10a3890d0>.key

tests/test_api.py:104: AssertionError
```