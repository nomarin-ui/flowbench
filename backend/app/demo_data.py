"""Synthetic demo data for a made-up retail company.

Generates the 7 tables from the demo data plan in docs/architecture.md and writes them to a
DuckDB file (default: data/demo.duckdb, schema ``sales``), so they read as
``demo.sales.<table>``. The output is the same for the same seed and scale.

Built-in story for the dashboard:
- monthly seasonality, busier weekends and a holiday peak (mid-November to Christmas)
- one struggling region (East) whose share of orders falls steadily
- one campaign that works ("Spring Social Push", April 2025) and lifts orders while it runs

Deliberate data-quality problems for the profiling features:
- about 2% of customers have no region
- about 1% duplicate customers (same name and email, different customer_id)
- a few odd order lines: discount above 100% and negative quantities
- about 15 orders placed before the customer signed up (the customer's signup date is a day
  after their first order)

Run: ``python -m app.demo_data [--seed 42] [--scale 1.0] [--out PATH]``
"""

from __future__ import annotations

import argparse
import csv
import math
import random
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb
from faker import Faker

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "data" / "demo.duckdb"
DEFAULT_SEED = 42

START = date(2024, 1, 1)
END = date(2026, 11, 30)

REGIONS = ["North", "South", "East", "West", "Central"]
REGION_SHARE = {"North": 0.24, "South": 0.22, "East": 0.20, "West": 0.20, "Central": 0.14}
STRUGGLING_REGION = "East"
STRUGGLING_END_FACTOR = 0.35  # East's weight falls linearly from 1.0 to this by END

SEGMENTS = ["Consumer", "Small Business", "Corporate"]
SEGMENT_WEIGHTS = [0.70, 0.20, 0.10]

# Month 1..12 → relative order volume
SEASONALITY = [0.80, 0.78, 0.90, 1.00, 1.00, 1.05, 1.00, 0.95, 1.00, 1.05, 1.20, 1.45]
HOLIDAY_PEAK = 1.6  # extra factor from 15 November to 24 December
WEEKEND_FACTOR = 1.2
YEARLY_GROWTH = 0.08

WINNING_CAMPAIGN = {
    "name": "Spring Social Push",
    "channel": "social",
    "start": date(2025, 4, 7),
    "end": date(2025, 5, 4),
    "spend": Decimal("42000.00"),
    "lift": 1.6,
}

CATEGORIES: dict[str, tuple[list[str], tuple[int, int]]] = {
    "Electronics": (
        ["Headphones", "Speaker", "Charger", "Keyboard", "Monitor", "Webcam"],
        (15, 400),
    ),
    "Home & Kitchen": (
        ["Kettle", "Blender", "Pan Set", "Knife Block", "Toaster", "Lamp"],
        (10, 150),
    ),
    "Garden": (["Hose", "Planter", "Pruner", "Lawn Chair", "Bird Feeder", "Grill"], (8, 300)),
    "Sports": (
        ["Yoga Mat", "Dumbbells", "Water Bottle", "Running Belt", "Tent", "Racket"],
        (8, 250),
    ),
    "Toys": (["Puzzle", "Building Set", "Plush Bear", "Board Game", "Kite", "Train Set"], (6, 90)),
    "Beauty": (
        ["Shampoo", "Face Cream", "Hair Dryer", "Perfume", "Brush Set", "Nail Kit"],
        (5, 120),
    ),
    "Books": (["Cookbook", "Novel", "Travel Guide", "Atlas", "Notebook", "Comic"], (5, 45)),
    "Clothing": (["T-Shirt", "Hoodie", "Rain Jacket", "Sneakers", "Scarf", "Cap"], (10, 160)),
}
ADJECTIVES = ["Classic", "Compact", "Deluxe", "Eco", "Essential", "Lite", "Max", "Nova",
              "Pro", "Smart", "Studio", "Urban"]  # fmt: skip

CAMPAIGN_CHANNELS = ["email", "social", "search", "display", "tv", "print"]
RETURN_REASONS = ["Damaged", "Wrong item", "Not as described", "Changed mind", "Too late"]
LINE_COUNTS = [1, 2, 3, 4, 5, 6]
LINE_COUNT_WEIGHTS = [0.22, 0.24, 0.20, 0.15, 0.11, 0.08]
QUANTITIES = [1, 1, 1, 1, 2, 2, 3, 4, 5]
DISCOUNTS = [Decimal("0.00")] * 6 + [Decimal(d) for d in ("0.05", "0.10", "0.15", "0.20")]
HOLIDAY_DISCOUNTS = DISCOUNTS + [Decimal("0.25"), Decimal("0.25")]

# Column names and DuckDB types per table, in output order.
SCHEMA: dict[str, list[tuple[str, str]]] = {
    "customers": [("customer_id", "INTEGER"), ("name", "VARCHAR"), ("email", "VARCHAR"),
                  ("segment", "VARCHAR"), ("region", "VARCHAR"), ("signup_date", "DATE")],
    "products": [("product_id", "INTEGER"), ("name", "VARCHAR"), ("category", "VARCHAR"),
                 ("list_price", "DECIMAL(10,2)"), ("cost", "DECIMAL(10,2)")],
    "stores": [("store_id", "INTEGER"), ("city", "VARCHAR"), ("region", "VARCHAR"),
               ("channel", "VARCHAR")],
    "orders": [("order_id", "INTEGER"), ("customer_id", "INTEGER"), ("store_id", "INTEGER"),
               ("order_date", "DATE"), ("status", "VARCHAR")],
    "order_lines": [("order_line_id", "INTEGER"), ("order_id", "INTEGER"),
                    ("product_id", "INTEGER"), ("quantity", "INTEGER"),
                    ("unit_price", "DECIMAL(10,2)"), ("discount", "DECIMAL(4,2)")],
    "returns": [("return_id", "INTEGER"), ("order_line_id", "INTEGER"),
                ("return_date", "DATE"), ("reason", "VARCHAR")],
    "campaigns": [("campaign_id", "INTEGER"), ("name", "VARCHAR"), ("channel", "VARCHAR"),
                  ("start_date", "DATE"), ("end_date", "DATE"), ("spend", "DECIMAL(12,2)")],
}  # fmt: skip

Tables = dict[str, list[tuple]]


def generate(seed: int = DEFAULT_SEED, scale: float = 1.0) -> Tables:
    """Generate all demo tables as lists of row tuples (same output for the same arguments).

    ``scale`` shrinks customers, orders, order lines and returns (for fast tests);
    products, stores and campaigns are fixed in size.
    """
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)

    stores = _stores(fake)
    products = _products(rng)
    customers, true_region, duplicate_of = _customers(rng, fake, scale)
    campaigns = _campaigns(rng)
    orders = _orders(rng, scale, customers, true_region, duplicate_of, stores)
    order_lines = _order_lines(rng, orders, products, scale)
    returns = _returns(rng, orders, order_lines, scale)
    # A separate generator, so the planted problem doesn't change any other value.
    customers = _plant_early_orders(random.Random(seed + 1), customers, orders, duplicate_of, scale)
    return {
        "customers": customers,
        "products": products,
        "stores": stores,
        "orders": orders,
        "order_lines": order_lines,
        "returns": returns,
        "campaigns": campaigns,
    }


def _stores(fake: Faker) -> list[tuple]:
    """7 physical stores per region plus one web store per region (40 in total)."""
    rows: list[tuple] = []
    store_id = 1
    for region in REGIONS:
        cities: set[str] = set()
        while len(cities) < 7:
            cities.add(fake.city())
        for city in sorted(cities):
            rows.append((store_id, city, region, "store"))
            store_id += 1
        rows.append((store_id, "Online", region, "web"))
        store_id += 1
    return rows


def _products(rng: random.Random) -> list[tuple]:
    rows: list[tuple] = []
    per_category = 300 // len(CATEGORIES)  # 37, plus the remainder spread over the first ones
    extra = 300 - per_category * len(CATEGORIES)
    product_id = 1
    for i, (category, (nouns, (low, high))) in enumerate(CATEGORIES.items()):
        count = per_category + (1 if i < extra else 0)
        names = [f"{adj} {noun}" for adj in ADJECTIVES for noun in nouns]
        for name in sorted(rng.sample(names, count)):
            price = Decimal(f"{rng.uniform(low, high):.2f}")
            cost = (price * Decimal(f"{rng.uniform(0.55, 0.75):.2f}")).quantize(Decimal("0.01"))
            rows.append((product_id, name, category, price, cost))
            product_id += 1
    return rows


def _customers(
    rng: random.Random, fake: Faker, scale: float
) -> tuple[list[tuple], dict[int, str], dict[int, int]]:
    """Customers, each customer's real region (even when it is blanked out) and duplicates."""
    count = max(200, round(5000 * scale))
    rows: list[tuple] = []
    true_region: dict[int, str] = {}
    regions = list(REGION_SHARE)
    weights = list(REGION_SHARE.values())
    for customer_id in range(1, count + 1):
        first, last = fake.first_name(), fake.last_name()
        email = f"{first}.{last}{customer_id}@example.com".lower()
        region = rng.choices(regions, weights)[0]
        true_region[customer_id] = region
        shown_region = None if rng.random() < 0.02 else region  # data-quality: missing region
        signup = START - timedelta(days=rng.randint(30, 4 * 365))
        segment = rng.choices(SEGMENTS, SEGMENT_WEIGHTS)[0]
        rows.append((customer_id, f"{first} {last}", email, segment, shown_region, signup))

    # Data-quality: about 1% duplicates with the same name and email but a new id.
    duplicate_of: dict[int, int] = {}
    next_id = count + 1
    for original in sorted(rng.sample(rows, max(2, round(count * 0.01))), key=lambda r: r[0]):
        _, name, email, segment, region, signup = original
        later_signup = signup + timedelta(days=rng.randint(1, 400))
        rows.append((next_id, name, email, segment, region, later_signup))
        true_region[next_id] = true_region[original[0]]
        duplicate_of[original[0]] = next_id
        next_id += 1
    return rows, true_region, duplicate_of


def _campaigns(rng: random.Random) -> list[tuple]:
    rows: list[tuple] = []
    winner_at = 23  # position of the winning campaign among the 60
    total_days = (END - START).days
    for i in range(60):
        campaign_id = i + 1
        if i == winner_at:
            w = WINNING_CAMPAIGN
            rows.append((campaign_id, w["name"], w["channel"], w["start"], w["end"], w["spend"]))
            continue
        channel = rng.choice(CAMPAIGN_CHANNELS)
        start = START + timedelta(days=rng.randint(0, total_days - 50))
        end = start + timedelta(days=rng.randint(14, 45))
        spend = Decimal(f"{rng.uniform(5_000, 150_000):.2f}")
        name = f"{channel.title()} campaign {start:%b %Y} #{campaign_id}"
        rows.append((campaign_id, name, channel, start, end, spend))
    return rows


def _day_weight(day: date) -> float:
    weight = SEASONALITY[day.month - 1]
    if date(day.year, 11, 15) <= day <= date(day.year, 12, 24):
        weight *= HOLIDAY_PEAK
    if day.weekday() >= 5:
        weight *= WEEKEND_FACTOR
    weight *= (1 + YEARLY_GROWTH) ** ((day - START).days / 365)
    if WINNING_CAMPAIGN["start"] <= day <= WINNING_CAMPAIGN["end"]:
        weight *= WINNING_CAMPAIGN["lift"]
    return weight


def _progress(day: date) -> float:
    """0.0 at START, 1.0 at END."""
    return (day - START).days / (END - START).days


def _orders(
    rng: random.Random,
    scale: float,
    customers: list[tuple],
    true_region: dict[int, str],
    duplicate_of: dict[int, int],
    stores: list[tuple],
) -> list[tuple]:
    count = max(500, round(120_000 * scale))
    days = [START + timedelta(days=i) for i in range((END - START).days + 1)]
    order_days = sorted(rng.choices(days, [_day_weight(d) for d in days], k=count))

    duplicate_ids = set(duplicate_of.values())
    signup = {row[0]: row[5] for row in customers}
    by_region: dict[str, list[int]] = {r: [] for r in REGIONS}
    for row in customers:
        if row[0] not in duplicate_ids:
            by_region[true_region[row[0]]].append(row[0])
    physical = {r: [s[0] for s in stores if s[2] == r and s[3] == "store"] for r in REGIONS}
    web = {r: next(s[0] for s in stores if s[2] == r and s[3] == "web") for r in REGIONS}

    rows: list[tuple] = []
    for order_id, day in enumerate(order_days, start=1):
        progress = _progress(day)
        weights = [
            REGION_SHARE[r]
            * (1 - (1 - STRUGGLING_END_FACTOR) * progress if r == STRUGGLING_REGION else 1)
            for r in REGIONS
        ]
        region = rng.choices(REGIONS, weights)[0]
        customer_id = rng.choice(by_region[region])
        # Some orders go to the duplicate's id, but never before the duplicate signed up.
        # rng.random() is always called first so the random sequence stays the same.
        if customer_id in duplicate_of and rng.random() < 0.3:
            duplicate_id = duplicate_of[customer_id]
            if day >= signup[duplicate_id]:
                customer_id = duplicate_id
        web_share = 0.15 + 0.15 * progress
        store_id = web[region] if rng.random() < web_share else rng.choice(physical[region])
        if (END - day).days < 10 and rng.random() < 0.5:
            status = "pending"
        elif rng.random() < 0.04:
            status = "cancelled"
        else:
            status = "completed"
        rows.append((order_id, customer_id, store_id, day, status))
    return rows


def _plant_early_orders(
    rng: random.Random,
    customers: list[tuple],
    orders: list[tuple],
    duplicate_of: dict[int, int],
    scale: float,
) -> list[tuple]:
    """Data-quality: move a few customers' signup to the day after their first order, so that
    order comes before the signup (about 15 orders at scale 1)."""
    first_order: dict[int, date] = {}
    for _, customer_id, _, day, _ in orders:  # orders are sorted by day
        first_order.setdefault(customer_id, day)
    duplicates = set(duplicate_of) | set(duplicate_of.values())
    candidates = sorted(c for c in first_order if c not in duplicates)
    chosen = set(rng.sample(candidates, max(2, round(15 * scale))))
    return [
        (*row[:5], first_order[row[0]] + timedelta(days=1)) if row[0] in chosen else row
        for row in customers
    ]


def _order_lines(
    rng: random.Random, orders: list[tuple], products: list[tuple], scale: float
) -> list[tuple]:
    # Some products sell much more than others.
    popularity = [1 / math.pow(rank, 0.6) for rank in range(1, len(products) + 1)]
    shuffled = products[:]
    rng.shuffle(shuffled)

    rows: list[tuple] = []
    line_id = 1
    for order_id, _customer, _store, day, _status in orders:
        k = rng.choices(LINE_COUNTS, LINE_COUNT_WEIGHTS)[0]
        picked = {p[0]: p for p in rng.choices(shuffled, popularity, k=k)}
        holiday = date(day.year, 11, 15) <= day <= date(day.year, 12, 24)
        for product_id, _name, _category, list_price, _cost in picked.values():
            discount = rng.choice(HOLIDAY_DISCOUNTS if holiday else DISCOUNTS)
            quantity = rng.choice(QUANTITIES)
            rows.append((line_id, order_id, product_id, quantity, list_price, discount))
            line_id += 1

    # Data-quality: a handful of odd values.
    odd = max(2, round(12 * scale))
    for i in rng.sample(range(len(rows)), odd * 2):
        line = list(rows[i])
        if odd > 0:
            line[5] = Decimal("1.50")  # discount above 100%
            odd -= 1
        else:
            line[3] = -line[3]  # negative quantity
        rows[i] = tuple(line)
    return rows


def _returns(
    rng: random.Random, orders: list[tuple], order_lines: list[tuple], scale: float
) -> list[tuple]:
    order_info = {o[0]: (o[3], o[4]) for o in orders}
    candidates = [line for line in order_lines if order_info[line[1]][1] == "completed"]
    count = min(len(candidates), max(20, round(8000 * scale)))
    rows: list[tuple] = []
    for return_id, line in enumerate(
        sorted(rng.sample(candidates, count), key=lambda line: line[0]), start=1
    ):
        order_date = order_info[line[1]][0]
        return_date = min(END, order_date + timedelta(days=rng.randint(2, 30)))
        rows.append((return_id, line[0], return_date, rng.choice(RETURN_REASONS)))
    return rows


def write_duckdb(tables: Tables, out: Path) -> None:
    """Write the tables into schema ``sales`` of a new DuckDB file (replacing ``out``)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = out.with_suffix(".tmp.duckdb")
    tmp_db.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp_dir:
        con = duckdb.connect(str(tmp_db))
        try:
            con.execute("CREATE SCHEMA sales")
            for name, rows in tables.items():
                csv_path = Path(tmp_dir) / f"{name}.csv"
                with csv_path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    writer.writerows(["" if v is None else v for v in row] for row in rows)
                columns = ", ".join(f"'{col}': '{typ}'" for col, typ in SCHEMA[name])
                con.execute(
                    f"CREATE TABLE sales.{name} AS SELECT * FROM read_csv(?, header = false, "
                    f"nullstr = '', columns = {{{columns}}})",
                    [str(csv_path)],
                )
        finally:
            con.close()
    tmp_db.replace(out)


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the Flowbench demo database.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--scale", type=float, default=1.0, help="size factor, 1.0 = full")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    tables = generate(seed=args.seed, scale=args.scale)
    write_duckdb(tables, args.out)
    print(f"Wrote {args.out}")
    for name, rows in tables.items():
        print(f"  sales.{name:<12} {len(rows):>8,} rows")


if __name__ == "__main__":
    main()
