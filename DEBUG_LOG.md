# 第二轮日志
## BUG-101
### 现象
```
第一轮复测里有一道检索题没过：检索“鲑鱼波奇饭有没有芝麻”，前 5 条里应有 KB-040，你的服务返回的是 KB-003、KB-031、KB-021、KB-060、KB-001。这一条用原有的知识库就能复现。
```
我在提交 `9f5ba6a` 用原知识库跑
```bash
curl -X POST http://localhost:8000/api/retrieve \
-H "Content-Type: application/json" \
-d '{"query":"鲑鱼波奇饭有没有芝麻"}'
```
返回 KB-003#3, KB-031#5, KB-021#1, KB-060#2, KB-040#2,
在最后能返回 KB-040 ，但毕竟排名最末，需要优化

### 假设
- [ ] 过敏原的表格表头太长，吃了归一化的亏(把表头删的只剩 '| 商品编号 | 商品名称 | 芝麻 | 坚果 | 酒精 |' 后score 从7.163涨到 9.722)
- [ ] jieba 切词不够好

### 修复
有几个优化方向。一个是在建索引时为 aliase 之类的导入 jieba 分词的词典。一个是把 表格拆开，别让表头太长导致归一化的问题。一个是看看不同分词模式的差异

进行了两个优化，如下

## BUG-101-1
### 现象
```bash
$ curl -X POST http://localhost:8000/debug/retrieve \
-H "Content-Type: application/json" \
-d '{"query":"鲑鱼波奇饭有没有芝麻"}'  | jq '.debug.term_weights' # 看分词权重
{
  "鲑鱼": 1.0,
  "波奇饭": 1.0,
  "没有": 1.0,
  "有没有": 1.0,
  "芝麻": 1.0
}
```
“鲑鱼波奇饭”应该分为一个词

### 假设
jieba 不认识“鲑鱼波奇饭”

### 验证
项目中没有自定义词典

### 根因
修复前的 `kbqa/tokenizer.py` 直接导入 Jieba 默认分词函数，第 35 行用它处理汉字片段。别名表没有接入该分词器。

### 修复
提交 `75f2c98` 从 aliases 生成纯中文用户词典，并在构建倒排表前加载。修复后 KB-040 从第五名升至第四名

### 回归测试
test_index_loads_chinese_alias_dictionary_on_build_and_cache_hit。修复前因查询词缺少 牛肉波奇饭 跑红。修复后通过。

## BUG-101-2
### 现象
用新增的 debug 接口看分词权重，发现把“鲑鱼波奇饭”，拆成了“鲑鱼”和“鲑鱼波奇饭”，独立记分，导致含“鲑鱼波奇饭”的 KB-003 在鲑鱼和鲑鱼波奇饭上加了两次分。
```
$ curl -X POST http://localhost:8000/debug/retrieve \
-H "Content-Type: application/json" \
-d '{"query":"鲑鱼波奇饭有没有芝麻"}'  | jq '.debug.term_weights'
{
  "鲑鱼": 1.0,
  "鲑鱼波奇饭": 1.0,
  "没有": 1.0,
  "有没有": 1.0,
  "芝麻": 1.0
}
```

### 假设
使用的 jieba 分词模式不合适。

### 验证
官方文档：
```md
精确模式，试图将句子最精确地切开，适合文本分析；
搜索引擎模式，在精确模式的基础上，对长词再次切分，提高召回率，适合用于搜索引擎分词。
```
第一轮因为 /api/retrieve 是做检索的，以为用搜索引擎模式合适，但根据描述，因为搜索引擎模式会把长词切分，所以导致一些专有名词，比如鲑鱼波奇饭，会因被切开计两次分。精确模式更适合。

### 修复
提交 `d492d8a`。
换到精确模式后，如下，长词不再被切开，而 KB-040 从第四名提升到第一
```bash
curl -X POST http://localhost:8000/debug/retrieve \
-H "Content-Type: application/json" \
-d '{"query":"鲑鱼波奇饭有没有芝麻"}'  | jq '.debug.term_weights'
{
  "鲑鱼波奇饭": 1.0,
  "有没有": 1.0,
  "芝麻": 1.0
}

curl -X POST http://localhost:8000/api/retrieve \
-H "Content-Type: application/json" \
-d '{"query":"鲑鱼波奇饭有没有芝麻"}'  | jq '.results[].chunk_id'
"KB-040#2"
"KB-021#1"
"KB-022#1"
"KB-001#3"
"KB-003#3"
```
### 回归测试
仅是改变 jieba 分词模式，无新增测试


## BUG-102
### 现象
数据中 amount 为 0 的也算进了健康检查的 valid_sales_rows，不符合 API_CONTRACT 的“`valid_sales_rows`：按 KB-001 清洗后保留的明细行数（销售行 + 退款行）。”

### 复现
往 clean.db 里 insert 一条 amount 为 0 的数据后请求 /api/health ，valid_sales_rows 加一。(之后 make rebuild 重新构建 clean.db)

### 假设
直接统计了clean.db 中 sales_clean 的行数

### 验证
在库里搜索 valid_sales_rows 找到对应逻辑

### 根因
根因`kbqa/tool.py`的`DataTools.valid_sales_rows()`直接统计行数，没有排除 amount 为0的行

### 修复
提交 `5654590` 在计数查询中添加 WHERE amount_cents < 0 OR amount_cents > 0。

### 回归测试
新增 test_health_counts_only_nonzero_sales_rows 修复前的实际失败输出如下。
```
>       assert response.json()["valid_sales_rows"] == 5
E       assert 6 == 5

tests/test_api.py:89: AssertionError
```

### AI 用法
根因锁定，修复自己来的，AI 补一下测试


## BUG-103
### 现象
对文件名 KB 编号和文件头中 doc_id 不同的情况，检索命中时，返回文件头的 doc_id ，和 API_CONTACT 不符。

### 复现
在 knowledge_base 临时增加 KB-100.md 内容为
```md
---
doc_id: KB-111
title: 指标口径手册 v3
type: 手册
status: 现行
effective_from: 2026-05-01
updated_at: 2026-05-01
---

罕见字罕见字
```
```bash
curl -s -X POST http://localhost:8000/api/retrieve \
-H "Content-Type: application/json" \
-d '{"query":"罕见字罕见字","top_k":1}'|jq
{
  "results": [
    {
      "doc_id": "KB-111",
      "chunk_id": "KB-111#1",
      "score": 31.9925,
      "text": "指标口径手册 v3\n罕见字罕见字"
    }
  ]
}
```

预期为文件名的 KB-100，实际为文件头 doc_id 

### 假设
索引时，doc_id 直接按文件头的来了，没有检查文件名和文件头不符合的情况

### 验证
AI 排查发现 loader 原先优先采用文件头的 doc_id，索引和切块沿用了这个值

### 根因
`kbqa/loader.py` `load_document()`。loader 原先优先采用文件头的 doc_id，索引和切块沿用了这个值。

### 修复
提交 `1a2ba57` 。统一从文件名提取 KB 编号，并增加文件名和文件头的冲突告警。

### 回归测试
`test_index_uses_filename_id_when_front_matter_conflicts` 修复前	`AssertionError: assert ('KB-111', 'KB-111#1') == ('KB-100', 'KB-100#1')`

`test_index_persists_front_matter_id_conflict_warning`	测试冲突告警

### AI 用法
AI 排查根因，修复写测试。

AI 写测试直接用我之前例子的 "罕见字罕见字" 填充在测试内的 KB 文件了，我让他改为长串连续字母避免增加罕见性。

## BUG-104
### 现象
在检索特定时期的内容时，没有返回当时有效的规定。
例如检索“2026年5月的时候外卖订单的退款期限是多久”，前 5 条里应有 KB-012

### 复现
检索 "2026年5月的时候外卖订单的退款期限是多久" ，返回 KB-013（2026.6.15 后有效的退款政策），预期 KB-012 (2025.10.1器有效)

```bash
 curl -s -X POST http://localhost:8000/api/retrieve \                                                  130 ↵
-H "Content-Type: application/json" \
-d '{"query":"2026年5月的时候外卖订单的退款期限是多久"}'|jq '.results[].chunk_id'
"KB-013#4"
"KB-001#5"
"KB-060#1"
"KB-025#3"
"KB-061#8"
```

### 假设
只对 "以前" 等关键字做了匹配（检索 ”以前外卖订单的退款期限是多久“ 时会返回 KB-012），没有关于日期相关的匹配规则

### 验证
AI 发现 Service.retrieve() 没有调用 parse_time() 解析时间，下游 retriever.serch() 只会检查“旧口径/以前”，没传入 as_of 时直接用默认的

### 根因
`kbqa/service.py` 的 `Service.retrieve()` 调用 search() 时省略了 as_of。检索器回退到默认的 2026-09-01，在打分前排除了当时已被取代的 KB-012。

### 修复
提交 `3132a9a`， 将解析得到的 as_of 传给检索器。解析出时间窗口时，按该时点筛选版本。只说“以前”等历史措辞时，继续走原有历史模式。

### 回归测试
新增 test_retrieve_filters_policy_versions_by_query_date 覆盖五月原句、新版生效日、无日期查询和“以前”查询。修复前 2 失败、2 通过，五月用例的实际断言如下。修复后 4 个用例全部通过。
```
AssertionError: assert 'KB-012' in ['KB-013', 'KB-901', 'KB-902', 'KB-903', 'KB-904']
```

### AI 用法
AI 排查根因，修复并补测试

## BUG-105
### 现象
尝试 parse_time() 解析能力，发现无法解析如 2026-1 一类的日期
```python
>>> parse_time("2026-1",today)
TimeSpec(windows=[], as_of=datetime.date(2026, 9, 1), year=2026, explicit=False, whole_period=False, first_month=False, future=False, relative_now=False, labels=[])
```
另外对没指定日期的 as_of 返回月末,判断修改为返回 1日更合适，
```python
>>> parse_time("2025年10月",today)
TimeSpec(windows=[('2025-10-01', '2025-10-31')], as_of=datetime.date(2025, 10, 31), year=2025, explicit=True, whole_period=False, first_month=False, future=False, relative_now=False, labels=['10月'])
```

### 假设
数字写法可能只匹配了带日的日期，遗漏了只写年月和使用点号的完整日期。

### 验证
用两份临时政策复现 6 月 15 日换版。修复前，查询“2026年6月的外卖订单退款期限是多久”时，前五条只有新版 KB-013，没有月初有效的 KB-012。修复后，同一句按 `2026-06-01` 筛选，返回 KB-012。明确指定 `2026-06-15` 时，返回 KB-013。

另用本地接口核对了容易混淆的两个年份。`2025年10月` 首条是 `KB-012#4`，`2026年10月` 首条是 `KB-013#6`。后者的判定日是 `2026-10-01`，此时 KB-012 已被取代。

### 根因
`starter/kbqa/timeparse.py:15–17` 的正则没有数字年月规则，完整日期规则也缺少点号分隔符。

### 修复
提交 `ac1cd38`。新增 `2026-1`、`2026-01`、`2026.1`、`2026/1` 的识别，并验证 `2026.1.1`、`2026/1/1`、`2026-1-1` 都保留为单日窗口。

只指定月份时，`as_of`原本取月末，修改为取当月 1 日，统计窗口仍覆盖整月。

### 回归测试

- `test_retrieve_filters_policy_versions_by_query_date[month-start-policy]` 使用临时政策验证月初选版。修复前实际报错如下，修复后通过。
  ```text
  AssertionError: assert 'KB-012' in ['KB-013', 'KB-901', 'KB-902', 'KB-903', 'KB-904']
  ```
- `test_numeric_year_month_keeps_full_window_and_uses_month_start` 的四种数字年月格式在修复前均因 `spec.explicit` 为 `False` 失败，修复后通过。
- `test_explicit_day_takes_precedence_over_month` 的 `2026.1.1` 和 `2026.1.15` 在补充点号支持前均返回空窗口，修复后分别解析为 1 日和 15 日。


## BUG-106
### 现象
核对 `/api/metrics/daily` 和 `/api/metrics/summary` 的计算口径时，发现同一天两个接口返回的 orders 与 aov 可能不同，之前已经把 summary 修复的符合 KB-001 所以 daily 不符合 KB-001

```sql
INSERT INTO sales_clean VALUES ('ORD102013','2027-01-01','S02','P05',2,0,'银行卡',0);
INSERT INTO sales_clean VALUES ('ORD102015','2027-01-01','S02','P05',1,10000,'银行卡',0);
```
用一笔 100 元订单和一笔 0 元订单，两边净营业额都是 100 元，`daily` 返回 orders 为 2、aov 为 50 元，`summary` 返回 orders 为 1 ，aov 为 100 元。

```bash
$ curl http://localhost:8000/api/metrics/daily\?end=2027-01-01\&start=2027-01-01 |jq
{
  "days": [
    {
      "date": "2027-01-01",
      "net_revenue": 100.0,
      "orders": 1,
      "aov": 100.0
    }
  ]
}

$ curl http://localhost:8000/api/metrics/summary\?end=2027-01-01\&start=2027-01-01 |jq
{
  "start": "2027-01-01",
  "end": "2027-01-01",
  "store_id": null,
  "product_id": null,
  "net_revenue": 100.0,
  "refund_amount": 0.0,
  "orders": 1,
  "aov": 100.0,
  "qty": 1
}
```

### 假设
两个接口分别执行聚合 SQL，有效订单条件可能不同。

### 验证
AI 发现两端口的代码逻辑不同

### 根因
修复前 `starter/kbqa/tools.py:129` 的 `daily_metrics()` 按 `is_refund = 0` 计有效订单，`starter/kbqa/cleaning.py:165` 将零金额行也标为 `is_refund = 0`。同一版本的 `starter/kbqa/tools.py:97` 按 `amount_cents > 0` 计有效订单，符合 KB-001。`daily` 多算的订单进入客单价分母。

### 修复
提交 `8d25c83`。两条 SQL 共用 `COUNT(DISTINCT CASE WHEN amount_cents > 0 THEN order_id END)`。`daily` 仍按天去重，`summary` 按整个区间去重。

### 回归测试
`test_metrics_daily_matches_summary_for_each_day` 对比带门店、商品筛选的日指标和单日汇总，覆盖零金额订单、仅有退款的日期和无数据日。修复前实际失败输出如下，修复后通过。
```text
Differing items:
{'orders': 3} != {'orders': 2}
{'aov': 14.34} != {'aov': 21.51}
```

## BUG-107
### 现象
根据 API_CONTACT/api/retrieve 接口，当索引里总 chunk 数不足时 `top_k` 才允许更少。
现有191个 chunk ，但如下，要求 tok_k 192时，只返回了 172 个。
```bash
curl -s -X POST http://localhost:8000/api/retrieve \
-H "Content-Type: application/json" \
-d '{"query":"鲑鱼","top_k":192}'|jq '.results | length'
172
```

### 假设
可能是旧的文档中 chunk 没返回

### 验证
看返回中有没有旧文档 KB-012, 发现没有
```bash
$ curl -s -X POST http://localhost:8000/api/retrieve \
-H "Content-Type: application/json" \
-d '{"query":"鲑鱼","top_k":192}'|jq | grep 'KB-012'
```

### 根因
`starter/kbqa/service.py:92` 按索引总量将目标数设为 191。`starter/kbqa/retriever.py:247–254` 排除了失效版本，随后第 294–307 行只从通过过滤的候选中补齐，因此最多只能返回 172 条。

### 修复
提交 `407df45`。/api/retrieve 优先使用符合版本条件的片段，仍不足时从被排除的片段中以 score=0 补齐。用修复后的代码复测同一请求，得到 191 个不重复的 chunk。

### 回归测试
扩展 `starter/tests/test_api.py` 中的 test_retrieve_filters_policy_versions_by_query_date，覆盖候选充足时的版本过滤，以及请求超过索引总量时的补齐。修复前 5 个参数用例报 AssertionError: assert 5 == 6，即索引有 6 个片段却只返回了 5 。

## BUG-108
### 现象
在独立目录用 `e375c8a` 的父提交重建索引，重跑公开题 R04“三文鱼那次断供供应商赔了多少钱”。前五条结果里有临时停售通知 `KB-021`，但缺少记载 8,600 元贷项的英文供应商邮件 `KB-022`。

### 假设
本次复查先检查查询里是否切出了“三文鱼”，再检查这个词是否触发了 `Salmon Poke` 扩写。

### 验证
分别用 `e375c8a^` 和 `e375c8a` 重建索引，在精确分词模式下以同一查询执行 `Retriever.search(top_k=5)`。两版都切出了 `三文鱼`，别名 `三文鱼poke` 也都被切成 `['三文鱼', 'poke']`。两版的别名识别与检索输出如下。

| 版本 | `mentions` | `expansions` | 前五片段 |
| --- | --- | --- | --- |
| 修复前 | `[]` | `[]` | `KB-021#3`、`KB-029#3`、`KB-061#4`、`KB-041#1`、`KB-051#3` |
| 修复后 | `['三文鱼poke']` | `['三文鱼poke', '鲑鱼波奇饭', 'Salmon Poke']` | `KB-021#3`、`KB-029#3`、`KB-022#1`、`KB-061#4`、`KB-041#1` |

### 根因
修复前的 `starter/kbqa/aliases.py:70–79` 要求查询包含完整别名，或命中别名至少 60% 的分词。`三文鱼` 只命中 `三文鱼poke` 的 1/2，别名识别将它跳过。`starter/kbqa/retriever.py:189–194` 依赖识别出的商品查找其他写法，因此这次查询没有用 `Salmon Poke` 参与评分。

### 修复
提交 `e375c8a` 保留已有的完整匹配和覆盖率规则，并补充中文简称匹配。查询中的纯中文词达到三个字且在整张别名表中只指向一个对象时，才补入该对象。同一对象的多个别名合并计算归属。

### 回归测试
将 `e375c8a` 的两条新增测试放到父提交的独立目录运行，实际得到 `2 failed`。在修复提交上重跑得到 `2 passed`。

- `test_retrieve_salmon_incident_from_chinese_short_name` 修复前报 `AssertionError: assert 'Salmon Poke' in []`。修复后同时确认 `KB-022` 进入前五，并且查询也包含完整门店名时能保留门店与商品两个对象。
- `test_partial_alias_requires_unique_chinese_word` 修复前报 `AssertionError: assert [] == ['三文鱼poke']`。修复后还确认共享词“北海道”和英文片段 `poke` 不触发补充识别。

修复提交的 `starter/tests` 全量运行结果为 `80 passed, 1 warning`。

## 判断
在 start 和 end 矛盾（start>end）时也不报错，只返回0和 null
```bash
curl http://localhost:8000/api/metrics/summary\?end=2021-06-30\&start=2026-06-01 |jq
{
  "start": "2026-06-01",
  "end": "2021-06-30",
  "store_id": null,
  "product_id": null,
  "net_revenue": 0.0,
  "refund_amount": 0.0,
  "orders": 0,
  "aov": null,
  "qty": 0
}
```

## AI 用法
我使用 Codex协助定位问题、实现修复并补充回归测试。

在收尾时，测了下测试是否依赖 knowledge_base ，发现 AI 又引入了依赖的测试，要求解耦。

---
# 第一轮日志
## BUG-001
### 现象 
尝试 `/api/health` 时发现 `kb_docs` 是 36 , `tree` 了一下发现 `kmowledge_base` 目录下总共36个文件，和 API_CONTRACT 不符。
看了一下 index.json docs 实际只有 25 个条目

### 假设
kb_docs 是直接统计 knowledge_base 中的文件数

### 验证
往 knowledge_base 中添加 tmp.txt 后不 rebuild 直接重新请求，返回的 kb_docs 加一

### 根因
kbqa/service.py:70 kb_docs 直接统计 `kb_dir` 下文件数

### 修复	
commit `6754d75`，改用 len(self.index.docs_meta) 统计当前索引。

### 回归测试
`test_api.py`新增 `test_health_counts_indexed_documents` 修复前报 `AssertionError: assert 2 == 1` 修复后通过

### AI用法
提示词："排查 /api/health 接口返回的 kb_docs 为 36 的原因。"
AI 发现根因的所在行。

## BUG-002
### 现象
make rebuild 失效。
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
显示说有缓存键，可能有缓存机制

### 验证
AI 排查 make rebuild 失效原因,发现 kbqa/index.py 的 `load_index()`  缓存命中就直接用，内容对不上就重建。

### 根因
kbqa/index.py 的 `content_key()` 中缓冲键只取决于索引、切块和分词的版本号，无法感知 knowledge_base 目录下内容变化

### 修复
commit `3271bbe` 。缓存键包含知识库文件的相对路径和内容。新增、修改、重命名或删除受支持的文件后会 make rebuild 会更新索引

### 回归测试
新增测试 `test_cached_index_tracks_knowledge_base_changes`。

## BUG-003
### 现象
检查 make rebuild 生成的 index.json 时，发现 docs 里缺少知识库中的 TXT 和 HTML 文件。

### 假设
- 目录扫描过滤后缀
- 索引 txt html 文件失败未报错

### 验证
AI 排查发现 SUPPORTED_SUFFIXES 后缀白名单只有 md markdown

### 根因
`starter/kbqa/loader.py` 的 `SUPPORTED_SUFFIXES` 原先只有 .md 和 .markdown,而 `knowledge_base_paths()` 按白名单过滤

### 修复
提交 `9a1433f`，将 .txt、`.html` 加入白名单，由现有解析逻辑处理

### 回归测试
新增测试 `test_index_includes_numbered_non_markdown_documents` 
修复前：
```bash
============= short test summary info ==============
FAILED tests/test_index.py::test_index_includes_numbered_non_markdown_documents[plain-text] - AssertionError: assert 'KB-100' in {}
FAILED tests/test_index.py::test_index_includes_numbered_non_markdown_documents[html] - AssertionError: assert 'KB-100' in {}
```

## BUG-004
### 现象
report.md 报告中，health 的问题期望 18168 实际 17839 差了 329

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
因重复而抛弃的有 429 ,猜测是重复判断逻辑出错

### 验证
找到去重逻辑。
根据 KB-001 ，"关于第 6 条要特别说明：只有订单号、日期、门店、商品、数量、金额、支付方式这七个字段规范化之后**完全一致**的行，才算重复行。"
AI 发现代码中的判断逻辑和如上不符。

### 根因
`kbqa/cleaning.py` 的 `clean_rows()` 判断重复和记录已见明细时都只用了 `order_id`。

### 修复
提交 `7fbcb81`。按七字段元组判断和记录重复，保留同订单下有差异的明细。

### 回归测试
新增`test_rebuild_deduplicates_normalised_rows_without_losing_order_items` 修复前报 `assert 3 == 1`，修复后通过。

### AI 用法
关于 BUG-004 ~ BUG-008 。根据 report.md 报告的 health 期望 18168 实际 17839 差了 329，判断对 POS 的数据清洗有问题。
提示词：“排查数据清洗相关逻辑，根据 KB-001 ，排查 '规范化'和'剔除'的代码逻辑是否符合 KB-001要求” 给到codex gpt6.2 sol medium，找到 BUG4-8的 BUG并修复。

## BUG-005
### 现象
数量 `1.9` 被截成 `1` 并入库。数量为 `Infinity` 或超出 SQLite 整数范围时，重建抛出 `OverflowError`。

### 假设
数量解析在确认值为整数且可入库之前就转换成了 Python 整数。

### 验证
分别导入 `1.9`、`Infinity` 和 `9223372036854775808`，每份数据另有一条数量为 `2.0` 的正常明细。

### 根因
`kbqa/cleaning.py` 的 `parse_qty()` 直接使用 `int(Decimal(text))`，会截断小数。无穷值在转换时抛异常，超范围的整数在 SQLite 写入时抛异常。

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
`kbqa/cleaning.py`的`parse_amount()` 用 `translate()` 删除任意位置的空白和货币符号，再用 `to_integral_value()` 将金额舍入到分。

### 修复
提交 `eea934c`。只处理首尾空白和金额前缀，校验数字格式。需要舍入或超出 SQLite 整数范围的金额记入现有的不可解析金额计数。

### 回归测试
`test_rebuild_excludes_amounts_that_cannot_be_parsed_as_exact_cents` 的 5 个用例修复前均失败，修复后均通过。两条合法金额分别以 `-3800` 和 `3800` 分入库。

## BUG-007
### 现象
日期 `2026-7-5` 和 `5-7-2026` 都能通过清洗。 不符合 KB-001 的“`date` 接受三种格式，`YYYY-MM-DD`、`YYYY/M/D`、`DD-MM-YYYY`。”

### 假设
连字符日期的解析允许月和日使用一位数字。

### 验证
分别导入这两种日期，再用手册允许的 `2026/7/5` 做对照。

### 根因
`kbqa/cleaning.py`的`parse_date()` 用于 `YYYY-MM-DD` 和 `DD-MM-YYYY` 的正则都将月和日设置为一到两位。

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


## BUG-009
### 现象
以 punlic_question 的 M01 为例, summary 的输出和预期不符

### 假设
- clean 的数据仍不符合预期
- 数据没问题，但计算逻辑出错

### 验证
按 KB-001 直接汇总 M01 区间内清洗后的金额。

```sql
-- starter/var/clean.db
-- net_revenue
SELECT SUM(amount_cents)
FROM sales_clean
WHERE date BETWEEN '2026-06-01' AND '2026-06-30';
-- 15771700

-- refund_amount
select -SUM(amount_cents)
FROM sales_clean
WHERE 
    date BETWEEN '2026-06-01' AND '2026-06-30' 
and amount_cents<0;
-- 71100

-- orders
SELECT count( DISTINCT order_id)
FROM sales_clean
WHERE     date BETWEEN '2026-06-01' AND '2026-06-30' 
and amount_cents>0;
-- 4286
```
在 clean.db 执行如上 SQL 后发现结果都符合预期，判断清洗后的数据没问题，问题在 summary 接口下的代码逻辑。

### 根因
`kbqa/tools.py`的`DataTools.query_metrics()` 在 SQL 中过滤了退款行，退款金额又固定为 0，导致净营业额和销量都漏减退款。`COUNT(*)` 把同一订单的多条销售明细重复计单，也导致客单价的分母错误。

### 修复
提交 `f766ad6`。在筛选后的明细中汇总净额和退款金额，正金额销售行按 `order_id` 去重，销量按销售件数减退款件数。退款按退款行自己的日期归属。客单价用净营业额除以有效订单数，四舍五入到两位，没有有效订单时返回 `null`。

### 回归测试
- `test_metrics_summary_counts_refunds_on_the_refund_date` 覆盖跨日退款和门店、商品筛选。修复前仅有退款当天的净营业额、退款金额、销量均为 0，修复后分别为 -38 元、38 元、-1 件。
- `test_metrics_summary_counts_each_sales_order_once_for_aov` 覆盖同单多商品、零金额行和客单价舍入。修正退款聚合后，订单数仍为 3，客单价为 14 元。完成订单去重后，订单数为 2，客单价为 21.01 元。

### AI 用法
提示词 "梳理 GET /api/metrics/summary 的核心链路逻辑，罗列与 KB-001 的差异" 了解当前代码逻辑。
提示词 "按照 KB-001 的 '指标定义' 修复 summary 接口的实现，先写测试再修复" 修复该BUG

## BUG-010
### 现象
html 解析丢失结构信息。
index.json 中 texts 的 KB-061 （原为 html），在 texts 中内容为
```
  "KB-061": "合味餐饮\n常见问题 FAQ\n最后更新：2026-03-01  |  维护：总部市场部  |  适用范围：Super Souper、Makai Poke、Juicy Bao Bao、Arigato Sando、Super Tetsudo 五家门店\n怎么开发票？\n发票 小程序\n发票在小程序“我的订单”里自助开具。找到对应订单点“开发票”，填抬头和税号后提交，电子发票会发到填写的邮箱，通常几分钟....（后面省略）
```

### 假设
HTML 在解析时被压成了纯文本，FAQ 的标题层级和表格列信息在切块前已经丢失。

### 验证
在 `KB-061` 中，HTML 源码有 7 个问题标题，解析后的正文只有普通文本行。
AI 发现切块器生成了 3 个普通片段，但缓存只保留最后一个。

### 根因
- `starter/kbqa/loader.py:99-127` 把标题、段落和表格行都处理成换行，再去掉空行。第 232-237 行将提取后的纯文本交给下游。
- `starter/kbqa/chunker.py:18-20` 和第 55-71 行依赖 Markdown 标题和竖线表格识别结构。HTML 经过前一步后，FAQ 正文被识别成同一段落，再按长度切开。
- `starter/kbqa/index.py:171` 用 `doc_id` 作字典键。同篇文档的后续片段覆盖前面的片段，`KB-061` 的三块最终只剩 `#3`。

### 修复
提交 `decdf01`。提取 HTML 正文并移除页内噪声，用 `markdownify` 的 ATX 标题格式生成切块输入。同时保存可见正文用于引用核对。

### 回归测试
- `test_html_faq_preserves_question_boundaries_after_cache_reload` 修复前找不到第一个问题的独立片段，修复后两组问答都可在缓存 rebuild 后定位。
- `test_html_table_preserves_column_labels_and_cites_visible_row` 先复现了表格转成 Markdown 后引用原文行失败，修复后同时验证列名、回答内容和正文引用。

### AI 用法
提示词 "引入 `markdownify` 用于解析 HTML，先写测试再引入" ，AI 实现测试和 HTML 解析

## BUG-011
### 现象
index.json 中，md 和 txt 每篇只剩一个 chunk

### 假设
没有 chunk 编号较小的，可能前面的丢失或被覆盖了

### 验证
AI 排查发现 build_index() 对 md 和 txt 使用 (doc_id, "") 作为键。后面的 chunk 覆盖前面的。

### 根因
`kbqa/index.py`的 `build_index()` 对 md 和 txt 使用 (doc_id, "") 作为键。后面的 chunk 覆盖前面的。

### 修复
提交 `04dc0cc` 保留切块器输出的全部片段。

### 回归测试
- test_index_preserves_all_chunks_across_formats 测试知识库索引在处理不同格式的文档时，能否完整保留文档拆分后的所有 chunk，并且正确记录 chunk 的来源内容和编号。

### AI 用法
AI 实现测试和保留所有 chunk 的逻辑

## BUG-012
## 现象
POST /api/retrieve ，query 为“外卖订单多久内可以申请退款”。得到的结果都是 score 为0的

但 query 为“牛肉poke 含哪些过敏原”时，结果正常，score 大于0

### 假设
中文分词有问题

### 验证
query 为”白汤拉面含哪些过敏原" 类似 牛肉poke 提问，但纯中文，返回结果 score 都为0。

### 根因
kbqa/tokenizer normalise() ，分词纯按空白切词

### 修复
提交 `f2db3cb`。新增中文分析器。汉字片段使用 jieba 的搜索引擎模式，英文沿用现有的归一化和空白切词。

### 回归测试
- 新增 test_tokenizer.py 中三测试，测试分词
- 新增 test_retrieve_scores_unspaced_chinese_query() 测试对中文查询

### AI 用法
让 AI 为中文检索接入 jieba，并补回归测试，提示词如下
```
新增 chinese 分析器，底层用 jieba 分词的搜索引擎模式，并增加回归测试
规则：
对英文走现有流程，对中文走新增的 chinese 分析器
验收：
POST /api/retrieve 的query 为“白汤拉面含哪些过敏原" 后结果的score 不都为0

请先核对源码。能查清的项目事实自行核对；如果规则与现有业务约定冲突，
或必须扩大修改范围，请说明具体问题，再确认处理方式。
完成后说明修改内容、实际验证结果和仍未验证的部分。
检查失败时按上述规则定位原因，不要放宽规则来让测试通过。"
```

完成后，看新增的测试代码时发现 AI 把 KB-013 直接写进了预期结果。追问它来自哪里，确认测试是否依赖 knowledge_base 目录下文件，要求解耦改用临时知识库和测试自建文档。AI 改好后，我更改 knowledge_base 目录名后再跑测试，全绿，判断不再依赖 knowledge_base。 

## AI 用法
每个 BUG 的具体 AI 用法写在对应 BUG 下，这里总结整体的 AI 用法

我使用 Codex（主要是 GPT‑6.2 Sol）了解项目技术栈和解决的问题、梳理各接口功能，核心链路逻辑，协助定位问题、实现修复并补充回归测试。
