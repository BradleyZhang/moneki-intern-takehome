import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from kbqa.cleaning import build_clean_db, open_readonly


def create_pos_db(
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


def test_rebuild_deduplicates_normalised_rows_without_losing_order_items(tmp_path):
    source = tmp_path / "pos.db"
    target = tmp_path / "clean.db"
    create_pos_db(source, [
        ("ORD1", "2026/7/25", " s01 ", " p01 ", "1", " ¥38.00 ", "现金"),
        ("ORD1", "25-07-2026", "S01", "P01", "1", "38.00", "现金"),
        ("ORD1", "2026-07-25", "S01", "P02", "1", "20.00", "现金"),
        ("ORD1", "2026-07-26", "S01", "P01", "1", "-38.00", "现金"),
    ])

    report = build_clean_db(source, target)

    assert report.removed["6_duplicate_row"] == 1
    assert report.kept_sales_rows == 2
    assert report.kept_refund_rows == 1
    with closing(open_readonly(target)) as db:
        rows = db.execute("""
            SELECT order_id, date, product_id, amount_cents, is_refund
            FROM sales_clean ORDER BY date, product_id
        """).fetchall()
    assert [tuple(row) for row in rows] == [
        ("ORD1", "2026-07-25", "P01", 3800, 0),
        ("ORD1", "2026-07-25", "P02", 2000, 0),
        ("ORD1", "2026-07-26", "P01", -3800, 1),
    ]


@pytest.mark.parametrize("invalid_qty", ["1.9", "Infinity", "9223372036854775808"])
def test_rebuild_excludes_quantities_that_cannot_be_stored_as_integers(tmp_path, invalid_qty):
    source = tmp_path / "pos.db"
    target = tmp_path / "clean.db"
    create_pos_db(source, [
        ("ORD1", "2026-07-25", "S01", "P01", invalid_qty, "38.00", "现金"),
        ("ORD2", "2026-07-25", "S01", "P01", "2.0", "38.00", "现金"),
    ])

    report = build_clean_db(source, target)

    assert report.removed["3_qty_le_zero"] == 1
    with closing(open_readonly(target)) as db:
        rows = db.execute("SELECT order_id, qty FROM sales_clean").fetchall()
    assert [tuple(row) for row in rows] == [("ORD2", 2)]


@pytest.mark.parametrize(
    "invalid_amount",
    ["1 2.00", "12¥.00", "1.004", "Infinity", "92233720368547758.08"],
)
def test_rebuild_excludes_amounts_that_cannot_be_parsed_as_exact_cents(tmp_path, invalid_amount):
    source = tmp_path / "pos.db"
    target = tmp_path / "clean.db"
    create_pos_db(source, [
        ("ORD1", "2026-07-25", "S01", "P01", "1", invalid_amount, "现金"),
        ("ORD2", "2026-07-25", "S01", "P01", "1", " -¥38.00 ", "现金"),
        ("ORD3", "2026-07-25", "S01", "P01", "1", "¥38.000", "现金"),
    ])

    report = build_clean_db(source, target)

    assert report.note_unparseable_amount == 1
    with closing(open_readonly(target)) as db:
        rows = db.execute(
            "SELECT order_id, amount_cents, is_refund FROM sales_clean ORDER BY order_id"
        ).fetchall()
    assert [tuple(row) for row in rows] == [("ORD2", -3800, 1), ("ORD3", 3800, 0)]


@pytest.mark.parametrize("invalid_date", ["2026-7-5", "5-7-2026"])
def test_rebuild_requires_two_digit_days_and_months_in_hyphenated_dates(tmp_path, invalid_date):
    source = tmp_path / "pos.db"
    target = tmp_path / "clean.db"
    create_pos_db(source, [
        ("ORD1", invalid_date, "S01", "P01", "1", "38.00", "现金"),
        ("ORD2", "2026/7/5", "S01", "P01", "1", "38.00", "现金"),
    ])

    report = build_clean_db(source, target)

    assert report.removed["1_unparseable_date"] == 1
    with closing(open_readonly(target)) as db:
        rows = db.execute("SELECT order_id, date FROM sales_clean").fetchall()
    assert [tuple(row) for row in rows] == [("ORD2", "2026-07-05")]


def test_rebuild_uses_matching_normalised_ids_in_sales_and_dimensions(tmp_path):
    source = tmp_path / "pos.db"
    target = tmp_path / "clean.db"
    create_pos_db(
        source,
        [("ORD1", "2026-07-25", "S01", "P01", "1", "38.00", "现金")],
        store_id=" s01",
        product_ids=("p01 ",),
    )

    report = build_clean_db(source, target)

    assert report.kept_rows == 1
    with closing(open_readonly(target)) as db:
        rows = db.execute("""
            SELECT sales.store_id, sales.product_id, stores.store_name, products.product_name
            FROM sales_clean AS sales
            LEFT JOIN stores USING (store_id)
            LEFT JOIN products USING (product_id)
        """).fetchall()
    assert [tuple(row) for row in rows] == [("S01", "P01", "测试门店", "测试商品")]


def test_rebuild_preserves_existing_database_on_dimension_id_collision(tmp_path):
    source = tmp_path / "pos.db"
    target = tmp_path / "clean.db"
    create_pos_db(source, [("ORD1", "2026-07-25", "S01", "P01", "1", "38.00", "现金")])
    build_clean_db(source, target)
    existing = target.read_bytes()
    with closing(sqlite3.connect(source)) as db:
        db.execute("INSERT INTO products VALUES (' p01 ', '另一商品', '餐品', 50)")
        db.commit()

    with pytest.raises(ValueError, match="products.*P01"):
        build_clean_db(source, target)

    assert target.read_bytes() == existing
