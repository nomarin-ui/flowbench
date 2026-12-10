import random
from datetime import date, timedelta
from decimal import Decimal

import duckdb
import pytest
from faker import Faker

from app import demo_data
from app.demo_data import END, SCHEMA, START, WINNING_CAMPAIGN, generate, write_duckdb

SCALE = 0.05


@pytest.fixture(scope="module")
def tables() -> demo_data.Tables:
    return generate(seed=42, scale=SCALE)


def test_same_seed_gives_identical_data(tables: demo_data.Tables) -> None:
    assert generate(seed=42, scale=SCALE) == tables


def test_different_seed_gives_different_data(tables: demo_data.Tables) -> None:
    assert generate(seed=7, scale=SCALE)["orders"] != tables["orders"]


def test_row_counts_follow_the_plan(tables: demo_data.Tables) -> None:
    counts = {name: len(rows) for name, rows in tables.items()}
    assert counts["products"] == 300
    assert counts["stores"] == 40
    assert counts["campaigns"] == 60
    assert counts["orders"] == round(120_000 * SCALE)
    assert counts["customers"] == pytest.approx(5000 * SCALE * 1.01, rel=0.05)
    assert counts["order_lines"] == pytest.approx(350_000 * SCALE, rel=0.05)
    assert counts["returns"] == round(8000 * SCALE)


def test_rows_match_schema_width(tables: demo_data.Tables) -> None:
    for name, rows in tables.items():
        assert all(len(row) == len(SCHEMA[name]) for row in rows), name


def test_orders_stay_in_date_range_and_reference_valid_keys(tables: demo_data.Tables) -> None:
    customer_ids = {c[0] for c in tables["customers"]}
    store_ids = {s[0] for s in tables["stores"]}
    for _, customer_id, store_id, day, _ in tables["orders"]:
        assert START <= day <= END
        assert customer_id in customer_ids
        assert store_id in store_ids


def test_only_the_planted_orders_come_before_the_customers_signup(
    tables: demo_data.Tables,
) -> None:
    signup = {c[0]: c[5] for c in tables["customers"]}
    early = [o for o in tables["orders"] if o[3] < signup[o[1]]]
    customers = {o[1] for o in early}
    assert len(customers) == max(2, round(15 * SCALE))
    # Exactly the first order(s) of each planted customer: the signup is the next day.
    for customer_id in customers:
        days = {o[3] for o in early if o[1] == customer_id}
        assert days == {signup[customer_id] - timedelta(days=1)}


def test_full_scale_has_about_15_orders_before_signup() -> None:
    tables = generate(seed=42, scale=1.0)
    signup = {c[0]: c[5] for c in tables["customers"]}
    early = sum(1 for o in tables["orders"] if o[3] < signup[o[1]])
    assert 15 <= early <= 20


def test_orders_use_a_duplicate_id_only_after_its_signup() -> None:
    # One customer per region; North's customer 1 has a duplicate (6) who signs up mid-range.
    regions = ["North", "South", "East", "West", "Central"]
    customers = [(i + 1, "n", "e", "Consumer", r, START) for i, r in enumerate(regions)]
    duplicate_signup = date(2025, 6, 1)
    customers.append((6, "n", "e", "Consumer", "North", duplicate_signup))
    true_region = {c[0]: c[4] for c in customers}
    rng = random.Random(1)
    stores = demo_data._stores(Faker("en_US"))

    orders = demo_data._orders(rng, 0.05, customers, true_region, {1: 6}, stores)

    duplicate_days = [o[3] for o in orders if o[1] == 6]
    assert duplicate_days, "the duplicate id should still be used"
    assert min(duplicate_days) >= duplicate_signup


def _orders_per_day(orders: list[tuple], first: date, last: date) -> float:
    n = sum(1 for o in orders if first <= o[3] <= last)
    return n / ((last - first).days + 1)


def test_december_is_busier_than_the_rest_of_the_year(tables: demo_data.Tables) -> None:
    orders = tables["orders"]
    december = _orders_per_day(orders, date(2025, 12, 1), date(2025, 12, 31))
    feb_to_oct = _orders_per_day(orders, date(2025, 2, 1), date(2025, 10, 31))
    assert december > 1.5 * feb_to_oct


def test_struggling_region_loses_share(tables: demo_data.Tables) -> None:
    region_of_store = {s[0]: s[2] for s in tables["stores"]}

    def east_share(year: int) -> float:
        in_year = [o for o in tables["orders"] if o[3].year == year]
        east = sum(1 for o in in_year if region_of_store[o[2]] == "East")
        return east / len(in_year)

    assert east_share(2026) < 0.7 * east_share(2024)


def test_winning_campaign_lifts_orders(tables: demo_data.Tables) -> None:
    start, end = WINNING_CAMPAIGN["start"], WINNING_CAMPAIGN["end"]
    during = _orders_per_day(tables["orders"], start, end)
    before = _orders_per_day(tables["orders"], start - timedelta(days=28), start - timedelta(1))
    assert during > 1.3 * before
    assert any(c[1] == WINNING_CAMPAIGN["name"] for c in tables["campaigns"])


def test_data_quality_problems_are_present(tables: demo_data.Tables) -> None:
    customers = tables["customers"]
    assert any(c[4] is None for c in customers), "some customers should miss a region"
    emails = [c[2] for c in customers]
    assert len(emails) - len(set(emails)) >= 2, "there should be duplicate customers"
    duplicated = {e for e in emails if emails.count(e) > 1}
    dup_ids = {c[0] for c in customers if c[2] in duplicated}
    assert any(o[1] in dup_ids for o in tables["orders"])

    lines = tables["order_lines"]
    assert any(line[5] > Decimal("1") for line in lines), "a discount above 100%"
    assert any(line[3] < 0 for line in lines), "a negative quantity"

    signup = {c[0]: c[5] for c in customers}
    assert any(o[3] < signup[o[1]] for o in tables["orders"]), "an order before the signup"


def test_write_duckdb_creates_demo_sales_tables(tables: demo_data.Tables, tmp_path) -> None:
    out = tmp_path / "demo.duckdb"
    write_duckdb(tables, out)

    con = duckdb.connect(str(out), read_only=True)
    try:
        for name, rows in tables.items():
            assert con.execute(f"SELECT count(*) FROM demo.sales.{name}").fetchone() == (len(rows),)
        columns = con.execute("DESCRIBE demo.sales.order_lines").fetchall()
        assert [(c[0], c[1]) for c in columns] == SCHEMA["order_lines"]
        missing = con.execute("SELECT count(*) FROM demo.sales.customers WHERE region IS NULL")
        assert missing.fetchone()[0] > 0
    finally:
        con.close()
