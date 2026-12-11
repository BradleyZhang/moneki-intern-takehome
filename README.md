# Moneki 连锁餐饮经营问答服务（实习实操作业）

**结果：公开题库 22.00 / 22.00（100%）。** 初始为 7.00 / 22.00（31.8%），
缺陷的定位与修复过程见 [DEBUG_LOG](./DEBUG_LOG.md)。

## 环境

- Python 3.12+（本机用 3.12 建议路径，实测 3.14 也可跑）
- 依赖：`fastapi`、`uvicorn`...（详见 `starter/requirements.txt`）

## 跑起来

```bash
cd starter
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt    # 装了 uv 的，也可以用 make setup 代替这两行
make rebuild                                 # 从 ../data 和 ../knowledge_base 生成清洗表和检索索引
make run                                     # 服务起在 http://localhost:8000
```

## 重建命令

```bash
cd starter && make rebuild
```

## 测试

```bash
cd starter && make test
```

## 评测

```bash
python3 eval/run_eval.py --base-url http://localhost:8000 --questions eval/public_questions.jsonl
```

## 新增 api
POST  `/debug/retrieve` 

`POST /debug/retrieve` 使用与 `/api/retrieve` 相同的请求体，例如 `{"query": "外卖订单多久内可以申请退款", "top_k": 5}`。响应沿用同一套 `results`，之外增加顶层 `debug`。

- `term_weights`、`terms_outside_index`、`alias_concepts` 展示查询的实际分词权重、未入索引的词和别名展开。
- `parsed_time`、`effective_parameters`、`excluded_documents` 展示问句解析出的时间、实际使用的检索条件和文档排除原因。
- `candidates` 先列全部返回项，再列得分最高的至多 10 条未返回的有分候选。同文档限额前的排名见 `score_rank`，最终排名见 `result_rank`，两者均从 1 开始。`selection` 记录正常入选、限额或截断落选，以及同文档、零命中或被过滤的补位原因。
- `score_breakdown` 包含查询词和别名的 BM25 贡献、文档先验来源和实际倍率。候选分数保留排序时的精度，零命中或被过滤的补位项没有分数拆解。 