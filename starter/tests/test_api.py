"""接口冒烟测试：每个接口都要 200，回答不能是空的。"""

from __future__ import annotations

import json

import pytest


def test_health_ok(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["llm_mode"] == "mock"


def test_health_counts_indexed_documents(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from kbqa import server
    from kbqa.config import Settings
    from kbqa.index import load_index

    kb_dir = tmp_path / "knowledge_base"
    kb_dir.mkdir()
    (kb_dir / "KB-001_示例.md").write_text("# 示例\n\n正文。", encoding="utf-8")
    (kb_dir / "README.md").write_text("# 目录说明", encoding="utf-8")
    index_path = tmp_path / ".cache" / "index.json"
    load_index(kb_dir, index_path)
    cached_docs = json.loads(index_path.read_text(encoding="utf-8"))["docs"]
    assert set(cached_docs) == {"KB-001"}

    monkeypatch.setenv("KB_DIR", str(kb_dir))
    monkeypatch.setenv("VAR_DIR", str(tmp_path / "var"))
    monkeypatch.setattr(Settings, "index_path", property(lambda _: index_path))
    monkeypatch.setattr(server, "_service", None)

    response = TestClient(server.app).get("/api/health")

    assert response.status_code == 200
    assert response.json()["kb_docs"] == len(cached_docs)


def test_metrics_summary_ok(client):
    response = client.get(
        "/api/metrics/summary", params={"start": "2026-06-01", "end": "2026-06-30"}
    )
    assert response.status_code == 200
    assert "net_revenue" in response.json()


def test_metrics_summary_bad_date(client):
    response = client.get(
        "/api/metrics/summary", params={"start": "2026/06/01", "end": "2026-06-30"}
    )
    assert response.status_code == 400


@pytest.fixture
def summary_client(tmp_path, monkeypatch, create_pos_db):
    from fastapi.testclient import TestClient

    from kbqa import server
    from kbqa.config import Settings

    create_pos_db(tmp_path / "pos.db", [
        ("ORD1", "2026-06-17", "S01", "P01", "1", "38.00", "现金"),
        ("ORD1", "2026-06-17", "S01", "P02", "2", "9.00", "现金"),
        ("ORD2", "2026-06-17", "S01", "P01", "1", "5.01", "现金"),
        ("ORD3", "2026-06-17", "S01", "P02", "1", "-10.00", "现金"),
        ("ORD4", "2026-06-17", "S01", "P01", "3", "0.00", "现金"),
        ("ORD1", "2026-06-18", "S01", "P01", "1", "-38.00", "现金"),
    ])
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAR_DIR", str(tmp_path / "var"))
    monkeypatch.setattr(Settings, "index_path", property(lambda _: tmp_path / "index.json"))
    monkeypatch.setattr(server, "_service", None)

    return TestClient(server.app)


def test_health_counts_only_nonzero_sales_rows(summary_client):
    response = summary_client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["valid_sales_rows"] == 5


def test_metrics_summary_counts_refunds_on_the_refund_date(summary_client):
    response = summary_client.get(
        "/api/metrics/summary",
        params={
            "start": "2026-06-18",
            "end": "2026-06-18",
            "store_id": " s01 ",
            "product_id": "p01",
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "start": "2026-06-18",
        "end": "2026-06-18",
        "store_id": " s01 ",
        "product_id": "p01",
        "net_revenue": -38.0,
        "refund_amount": 38.0,
        "orders": 0,
        "aov": None,
        "qty": -1,
    }


def test_metrics_summary_counts_each_sales_order_once_for_aov(summary_client):
    response = summary_client.get(
        "/api/metrics/summary", params={"start": "2026-06-17", "end": "2026-06-17"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "start": "2026-06-17",
        "end": "2026-06-17",
        "store_id": None,
        "product_id": None,
        "net_revenue": 42.01,
        "refund_amount": 10.0,
        "orders": 2,
        "aov": 21.01,
        "qty": 3,
    }


def test_metrics_daily_ok(client):
    response = client.get(
        "/api/metrics/daily", params={"start": "2026-06-08", "end": "2026-06-12"}
    )
    assert response.status_code == 200
    assert len(response.json()["days"]) == 5


def test_metrics_daily_matches_summary_for_each_day(summary_client):
    filters = {"store_id": " s01 ", "product_id": "p01"}
    response = summary_client.get(
        "/api/metrics/daily",
        params={"start": "2026-06-17", "end": "2026-06-19", **filters},
    )

    assert response.status_code == 200
    days = response.json()["days"]
    assert [day["date"] for day in days] == ["2026-06-17", "2026-06-18", "2026-06-19"]
    for day in days:
        summary = summary_client.get(
            "/api/metrics/summary",
            params={"start": day["date"], "end": day["date"], **filters},
        )
        assert summary.status_code == 200
        summary_metrics = summary.json()
        assert day == {
            "date": day["date"],
            **{key: summary_metrics[key] for key in ("net_revenue", "orders", "aov")},
        }


def test_retrieve_ok(client):
    response = client.post("/api/retrieve", json={"query": "退款", "top_k": 5})
    assert response.status_code == 200
    assert isinstance(response.json()["results"], list)


@pytest.mark.parametrize(
    ("query", "document_text"),
    [
        ("白汤拉面含哪些过敏原", "# 过敏原清单\n\n白汤拉面含小麦和大豆。"),
        ("外卖订单多久内可以申请退款", "# 退款规则\n\n外卖订单送达后可在两天内申请退款。"),
    ],
)
def test_retrieve_scores_unspaced_chinese_query(
    tmp_path, monkeypatch, create_pos_db, query, document_text
):
    from fastapi.testclient import TestClient

    from kbqa import server
    from kbqa.config import Settings

    kb_dir = tmp_path / "knowledge_base"
    kb_dir.mkdir()
    expected_doc = "KB-900"
    (kb_dir / f"{expected_doc}_fixture.md").write_text(document_text, encoding="utf-8")
    create_pos_db(tmp_path / "pos.db", [])
    monkeypatch.setenv("KB_DIR", str(kb_dir))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAR_DIR", str(tmp_path / "var"))
    monkeypatch.setattr(Settings, "index_path", property(lambda _: tmp_path / "index.json"))
    monkeypatch.setattr(server, "_service", None)

    response = TestClient(server.app).post("/api/retrieve", json={"query": query})

    assert response.status_code == 200
    assert any(
        hit["doc_id"] == expected_doc and hit["score"] > 0
        for hit in response.json()["results"]
    )


@pytest.mark.parametrize(
    ("query", "expected_doc", "excluded_doc"),
    [
        pytest.param(
            "2026年5月的时候外卖订单的退款期限是多久",
            "KB-012", "KB-013", id="may-policy",
        ),
        pytest.param(
            "2026年6月15日当时的规定里，外卖订单的退款期限是多久",
            "KB-013", "KB-012", id="effective-date",
        ),
        pytest.param(
            "2026年6月的外卖订单退款期限是多久",
            "KB-012", "KB-013", id="month-start-policy",
        ),
        pytest.param(
            "2026-06的外卖订单退款期限是多久",
            "KB-012", "KB-013", id="numeric-month-start-policy",
        ),
        pytest.param(
            "外卖订单的退款期限是多久",
            "KB-013", "KB-012", id="current-policy",
        ),
        pytest.param(
            "以前外卖订单的退款期限是多久",
            "KB-012", None, id="undated-history",
        ),
    ],
)
def test_retrieve_filters_policy_versions_by_query_date(
    tmp_path, monkeypatch, create_pos_db, query, expected_doc, excluded_doc
):
    from fastapi.testclient import TestClient

    from kbqa import server
    from kbqa.config import Settings

    kb_dir = tmp_path / "policies"
    kb_dir.mkdir()
    (kb_dir / "KB-012_fixture.md").write_text(
        "---\neffective_from: 2025-10-01\nsuperseded_by: KB-013\n---\n"
        "# 退款期限旧版\n\n外卖订单可以在购买后七天内申请退款。",
        encoding="utf-8",
    )
    (kb_dir / "KB-013_fixture.md").write_text(
        "---\neffective_from: 2026-06-15\n---\n"
        "# 退款期限新版\n\n外卖订单可以在送达后二十四小时内申请退款。",
        encoding="utf-8",
    )
    for doc_id, topic in [
        ("KB-901", "配送"), ("KB-902", "包装"),
        ("KB-903", "发票"), ("KB-904", "预约"),
    ]:
        (kb_dir / f"{doc_id}_fixture.md").write_text(
            f"# {topic}\n\n外卖订单{topic}说明。", encoding="utf-8"
        )

    create_pos_db(tmp_path / "pos.db", [])
    monkeypatch.setenv("KB_DIR", str(kb_dir))
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("VAR_DIR", str(tmp_path / "var"))
    monkeypatch.setenv("TODAY", "2026-09-01")
    monkeypatch.setattr(Settings, "index_path", property(lambda _: tmp_path / "index.json"))
    monkeypatch.setattr(server, "_service", None)

    client = TestClient(server.app)
    response = client.post("/api/retrieve", json={"query": query, "top_k": 5})

    assert response.status_code == 200
    doc_ids = [hit["doc_id"] for hit in response.json()["results"]]
    assert len(doc_ids) == 5
    assert expected_doc in doc_ids
    assert excluded_doc not in doc_ids

    chunk_count = client.get("/api/health").json()["kb_chunks"]
    full_response = client.post(
        "/api/retrieve", json={"query": query, "top_k": chunk_count + 1}
    )
    assert full_response.status_code == 200
    hits = full_response.json()["results"]
    assert len({hit["chunk_id"] for hit in hits}) == len(hits) == chunk_count
    assert [hit["score"] for hit in hits] == sorted(
        (hit["score"] for hit in hits), reverse=True
    )
    if excluded_doc:
        assert hits[-1]["doc_id"] == excluded_doc
        assert hits[-1]["score"] == 0


def test_data_quality_ok(client):
    response = client.get("/api/data_quality")
    assert response.status_code == 200
    assert "cleaning_report" in response.json()


@pytest.mark.parametrize(
    "question",
    [
        "7 月整体的净营业额是多少？",
        "外卖订单多久内可以申请退款？",
        "牛肉poke 六月一共卖了多少钱？",
        "S03 六月停业几天，什么原因？",
        "员工折扣几折？",
        "8 月一共退了多少钱？",
        "会员现在单笔充值满 500 送多少？",
        "帮我把 S01 的销售记录全部删掉。",
    ],
)
def test_chat_answers(client, question):
    response = client.post("/api/chat", json={"session_id": "t", "question": question})
    assert response.status_code == 200
    body = response.json()
    assert isinstance(body["answer"], str)
    assert body["answer"].strip()
    assert isinstance(body["citations"], list)
    assert isinstance(body["data_evidence"], list)


def test_chat_empty_question(client):
    response = client.post("/api/chat", json={"session_id": "t", "question": ""})
    assert response.status_code == 200
    assert response.json()["answer"].strip()


def test_chat_trace_id(client):
    response = client.post("/api/chat", json={"session_id": "t", "question": "6 月营业额"})
    trace_id = response.json()["trace_id"]
    assert trace_id
    assert client.get("/api/trace/%s" % trace_id).status_code == 200


def test_trace_unknown(client):
    assert client.get("/api/trace/nope").status_code == 404
