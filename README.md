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