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

## BUG-003
### 现象
检查 make rebuild 生成的 index.json 时，发现 docs 里缺少知识库中的 TXT 和 HTML 文件。

### 假设
目录扫描过滤后缀
索引 txt html 文件失败未报错

### 验证
AI 排查发现 SUPPORTED_SUFFIXES 后缀白名单只有 md markdown

### 根因
starter/kbqa/loader.py 的 SUPPORTED_SUFFIXES 原先只有 .md 和 .markdown,而 `knowledge_base_paths()` 按白名单过滤

### 修复
9a1433f，将 .txt、`.html` 加入白名单，由现有解析逻辑处理

### 回归测试
新增测试 `test_index_includes_numbered_non_markdown_documents` 
修复前：
```bash
=============================================================== short test summary info ================================================================
FAILED tests/test_index.py::test_index_includes_numbered_non_markdown_documents[plain-text] - AssertionError: assert 'KB-100' in {}
FAILED tests/test_index.py::test_index_includes_numbered_non_markdown_documents[html] - AssertionError: assert 'KB-100' in {}
```

## BUG-004
### 现象
report.md 报告中，health 期望 18168 实际 17839 差了 329

### 假设
make rebuild 清洗数据时，清洗报告如下
```json
{
  "raw_rows": 18506,
  "removed": {
    "1_unparseable_date": 8,
    "2_empty_amount": 150,
    "3_qty_le_zero": 30,
    "4_store_not_in_stores": 10,
    "5_product_not_in_products": 40,
    "6_duplicate_row": 429,
    "note_unparseable_amount": 0
  },
  "kept_rows": 17839,
  "kept_sales_rows": 17802,
  "kept_refund_rows": 37
}
```
因重复抛弃的有 429 猜测时重复判断逻辑出错

### 验证
找到去重逻辑
根据 KB-001 ，"关于第 6 条要特别说明：只有订单号、日期、门店、商品、数量、金额、支付方式这七个字段规范化之后**完全一致**的行，才算重复行。"

用同订单的两件商品、一条完全重复明细和一条次日退款重建。预期删除 1 条，修复前删除 3 条。

### 根因
`clean_rows()` 构造了七字段元组，但判断重复和记录已见明细时都只用了 `order_id`。

### 修复
提交 `7fbcb81`。按七字段元组判断和记录重复，保留同订单下有差异的明细。

### 回归测试
`test_rebuild_deduplicates_normalised_rows_without_losing_order_items` 修复前报 `assert 3 == 1`，修复后通过。对仓库的 POS 数据执行 `make rebuild` 后，真正重复的明细为 100 条，保留 18,168 条，其中销售 18,086 条、退款 82 条。

## BUG-005
### 现象
数量 `1.9` 被截成 `1` 并入库。数量为 `Infinity` 或超出 SQLite 整数范围时，重建抛出 `OverflowError`。

### 假设
数量解析在确认值为整数且可入库之前就转换成了 Python 整数。

### 验证
分别导入 `1.9`、`Infinity` 和 `9223372036854775808`，每份数据另有一条数量为 `2.0` 的正常明细。

### 根因
`parse_qty()` 直接使用 `int(Decimal(text))`，会截断小数。无穷值在转换时抛异常，超范围的整数在 SQLite 写入时抛异常。

### 修复
提交 `e054801`。先检查数量是否有限、属于 SQLite 整数范围且没有小数部分，再转整数。异常数量沿用现有剔除桶。

### 回归测试
`test_rebuild_excludes_quantities_that_cannot_be_stored_as_integers` 的 3 个用例修复前均失败，修复后均通过。正常值 `2.0` 以整数 `2` 入库。

## BUG-006
### 现象
金额 `1 2.00` 和 `12¥.00` 都被解释成 12 元，`1.004` 被舍入成 1 元。无穷值或超出 SQLite 整数范围的金额会中止重建。

### 假设
金额解析删除了数字内部的字符，并在检查能否精确表示为分之前取整。

### 验证
用上述三种金额、`Infinity` 和超出 SQLite 整数范围的金额重建，对照合法金额 `-¥38.00` 和 `¥38.000`。

### 根因
`parse_amount()` 用 `translate()` 删除任意位置的空白和货币符号，再用 `to_integral_value()` 将金额舍入到分。

### 修复
提交 `eea934c`。只处理首尾空白和金额前缀，校验数字格式。需要舍入或超出 SQLite 整数范围的金额记入现有的不可解析金额计数。

### 回归测试
`test_rebuild_excludes_amounts_that_cannot_be_parsed_as_exact_cents` 的 5 个用例修复前均失败，修复后均通过。两条合法金额分别以 `-3800` 和 `3800` 分入库。

## BUG-007
### 现象
日期 `2026-7-5` 和 `5-7-2026` 都能通过清洗。

### 假设
连字符日期的解析允许月和日使用一位数字。

### 验证
分别导入这两种日期，再用手册允许的 `2026/7/5` 做对照。

### 根因
`parse_date()` 用于 `YYYY-MM-DD` 和 `DD-MM-YYYY` 的正则都将月和日设置为一到两位。

### 修复
提交 `d338b28`。按手册格式要求，连字符格式的月和日为两位，斜杠格式仍接受一位月和日。

### 回归测试
`test_rebuild_requires_two_digit_days_and_months_in_hyphenated_dates` 的 2 个用例修复前均报 `assert 0 == 1`，修复后均通过。对照行仍以 `2026-07-05` 入库。

## BUG-008
### 现象
维表编号含小写或首尾空白时，交易明细通过校验并入库，但清洗库里关联不到门店或商品。

### 假设
用来校验的维表 ID 已规范化，写入维表的 ID 仍是源值。

### 验证
用门店 ID ` s01`、商品 ID `p01 ` 和一条 `S01`、`P01` 明细重建。明细保留，但关联出的门店名和商品名都是 `NULL`。

### 根因
`build_clean_db()` 用规范化后的 ID 集合检查外键，写入门店和商品维表时用了未经规范化的行。

### 修复
提交 `8a3aa54`。写入维表和校验明细使用同一套规范化 ID。维表 ID 规范化后发生冲突时，在替换清洗库前报出维表和冲突 ID。

### 回归测试
`test_rebuild_uses_matching_normalised_ids_in_sales_and_dimensions` 修复前关联不到门店和商品，修复后通过。`test_rebuild_preserves_existing_database_on_dimension_id_collision` 验证冲突报错时保留上一次清洗库。

在独立工作树验证，`make test` 通过 34 项，评测器测试通过 106 项，另有 36 个子测试通过。`make rebuild` 的产物经查询确认无七字段重复明细，也无无法关联维表的明细。

### AI 用法
关于 BUG-004 ~ BUG-008 。根据 report.md 报告的 health 期望 18168 实际 17839 差了 329，判断对 POS 的数据清洗有问题。
提示词：“排查数据清洗相关逻辑，根据 KB-001 ，排查 规范化和剔除的代码逻辑是否符合 KB-001要求” 给到codex gpt6.2 sol medium，找到4-8的 BUG后修复。

## BUG-009
### 现象
以 M01 为例 summary 的输出和预期不符

### 假设
- clean 的数据仍不符合预期
- 数据没问题，但计算逻辑出错

### 验证
按 KB-001 直接汇总 M01 区间内清洗后的金额。

```sql
SELECT SUM(amount_cents)
FROM sales_clean
WHERE date BETWEEN '2026-06-01' AND '2026-06-30';
```

清洗表算出 15,771,700 分，与预期的 157,717 元一致。
修复前接口返回 158,428 元，退款金额为 0 元，订单数为 4,343 单。预期退款金额为 711 元，订单数为 4,286 单。
所以数据没问题，问题在代码逻辑

### 根因
`DataTools.query_metrics()` 在 SQL 中过滤了退款行，退款金额又固定为 0，导致净营业额和销量都漏减退款。`COUNT(*)` 把同一订单的多条销售明细重复计单，也导致客单价的分母错误。

### 修复
提交 `f766ad6`。在筛选后的明细中汇总净额和退款金额，正金额销售行按 `order_id` 去重，销量按销售件数减退款件数。退款按退款行自己的日期归属。客单价用净营业额除以有效订单数，四舍五入到两位，没有有效订单时返回 `null`。

### 回归测试
- `test_metrics_summary_counts_refunds_on_the_refund_date` 覆盖跨日退款和门店、商品筛选。修复前仅有退款当天的净营业额、退款金额、销量均为 0，修复后分别为 -38 元、38 元、-1 件。
- `test_metrics_summary_counts_each_sales_order_once_for_aov` 覆盖同单多商品、零金额行和客单价舍入。修正退款聚合后，订单数仍为 3，客单价为 14 元。完成订单去重后，订单数为 2，客单价为 21.01 元。

### AI 用法
提示词 "梳理 GET /api/metrics/summary 的核心链路逻辑，罗列与 KB-001 的差异" 了解当前代码逻辑。
提示词 "按照 KB-001 的 '指标定义' 修复 summary 接口的实现，先写测试再修复"