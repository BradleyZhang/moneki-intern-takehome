"""测试夹具。

检索这块在测试里整个换成固定返回，这样测试就不用跟着知识库一起改，
跑起来也快。要看真实检索效果直接起服务问两句就行。
"""

from __future__ import annotations

import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAKE_TEXT = "退款政策 v2 > 三、时限：外卖订单在订单送达后 24 小时内可以申请退款。"


@pytest.fixture
def create_pos_db():
    def create(
        path: Path,
        sales: list[tuple[str, str, str, str, str, str, str]],
        *,
        store_id: str = "S01",
        product_ids: tuple[str, ...] = ("P01", "P02"),
    ) -> None:
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE stores (store_id TEXT, store_name TEXT, category TEXT, district TEXT);
                CREATE TABLE products (product_id TEXT, product_name TEXT,
                                       product_category TEXT, unit_price REAL);
                CREATE TABLE sales (order_id TEXT, date TEXT, store_id TEXT, product_id TEXT,
                                    qty TEXT, amount TEXT, payment TEXT);
            """)
            db.execute("INSERT INTO stores VALUES (?, '测试门店', '餐饮', '浦东')", (store_id,))
            db.executemany(
                "INSERT INTO products VALUES (?, '测试商品', '餐品', 38)",
                [(product_id,) for product_id in product_ids],
            )
            db.executemany("INSERT INTO sales VALUES (?, ?, ?, ?, ?, ?, ?)", sales)
            db.commit()

    return create


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    from fastapi.testclient import TestClient

    from kbqa import retriever as retriever_module
    from kbqa import server
    from kbqa.config import Settings

    def fake_search(query, top_k=5, **kwargs):
        hit = retriever_module.Hit(
            doc_id="KB-013",
            chunk_id="KB-013#1",
            score=42.0,
            text=FAKE_TEXT,
            source_text=FAKE_TEXT,
            meta={"title": "退款政策 v2", "status": "现行"},
        )
        return retriever_module.SearchResult(
            hits=[hit][:top_k],
            query=query,
            terms=[],
            expansions=[],
            filtered=[],
            coverage=1.0,
        )

    workspace = tmp_path_factory.mktemp("api-smoke")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("VAR_DIR", str(workspace / "var"))
        for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
            patch.delenv(key, raising=False)
        patch.setattr(Settings, "index_path", property(lambda _: workspace / "index.json"))
        patch.setattr(server, "_service", None)
        patch.setattr(server.service().retriever, "search", fake_search)
        yield TestClient(server.app)
