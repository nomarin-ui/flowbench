"""Dashboard number formatting; the cases are shared with the frontend (numbers.test.ts)."""

import json
from pathlib import Path

import pytest

from app.engine.numbers import format_change, format_value

CASES = json.loads(
    (Path(__file__).resolve().parents[2] / "frontend" / "src" / "format-cases.json").read_text(
        encoding="utf-8"
    )
)


@pytest.mark.parametrize(
    "case", CASES["values"], ids=lambda c: f"{c['value']}-{c['format']}-{c['locale']}"
)
def test_format_value(case: dict) -> None:
    assert format_value(case["value"], case["format"], case["locale"]) == case["full"]
    assert format_value(case["value"], case["format"], case["locale"], short=True) == case["short"]


@pytest.mark.parametrize("case", CASES["changes"], ids=lambda c: f"{c['change']}-{c['locale']}")
def test_format_change(case: dict) -> None:
    assert format_change(case["change"], case["locale"]) == case["text"]


def test_decimals_and_text_values() -> None:
    from decimal import Decimal

    assert format_value(Decimal("1234.5"), "currency", "nl-NL") == "€ 1.235"
    assert format_value("North") == "North"
