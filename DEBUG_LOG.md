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