"""Number formatting for dashboards, the same as ``frontend/src/numbers.ts`` (both are tested
against ``frontend/src/format-cases.json``, so a highlight sentence written here shows its
numbers exactly like the tiles in the browser).

Formats: ``number``, ``currency`` (euro) and ``percent`` (0.061 → 6.1%). Locales differ only in
separators and where the euro sign goes. ``short`` abbreviates from 10,000 on: 412k, 1.2M, 3.4B
(one decimal below 100, none above; never for percentages).

Rounding is half away from zero on the float value, done the same way in both languages.
"""

from __future__ import annotations

import math
from typing import Any

# group separator, decimal separator, currency pattern, percent pattern
LOCALES: dict[str, tuple[str, str, str, str]] = {
    "nl-NL": (".", ",", "€ {}", "{}%"),
    "de-DE": (".", ",", "{} €", "{} %"),
    "en-GB": (",", ".", "€{}", "{}%"),
    "en-US": (",", ".", "€{}", "{}%"),
}
UNITS = ((1e9, 1e9, "B"), (1e6, 1e6, "M"), (1e4, 1e3, "k"))  # (from, divide by, unit)


def round_half_away(value: float, decimals: int) -> float:
    factor = 10**decimals
    return math.copysign(math.floor(abs(value) * factor + 0.5) / factor, value)


def digits(value: float, decimals: int, locale: str, *, trim: bool = False) -> str:
    """``1234.5`` → ``1.234,50`` (nl-NL, 2 decimals); ``trim`` drops a zero fraction."""
    group, point, _, _ = LOCALES[locale]
    rounded = round_half_away(value, decimals)
    text = f"{abs(rounded):.{decimals}f}"
    whole, _, fraction = text.partition(".")
    if trim and fraction.strip("0") == "":
        fraction = ""
    grouped = f"{int(whole):,}".replace(",", group)
    sign = "-" if rounded < 0 else ""
    return sign + grouped + (point + fraction if fraction else "")


def format_value(
    value: Any, fmt: str = "number", locale: str = "nl-NL", *, short: bool = False
) -> str:
    if value is None:
        return "–"
    if isinstance(value, bool) or not isinstance(value, int | float):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return str(value)
    value = float(value)
    _, _, currency, percent = LOCALES[locale]
    if fmt == "percent":
        return percent.format(digits(value * 100, 1, locale, trim=True))
    text = None
    if short:
        for start, size, unit in UNITS:
            if abs(value) >= start:
                scaled = value / size
                text = digits(scaled, 1 if abs(scaled) < 100 else 0, locale, trim=True) + unit
                break
    if text is None:
        small = abs(value) < 100 and not float(value).is_integer()
        text = digits(value, 2 if small else 0, locale)
    return currency.format(text) if fmt == "currency" else text


def format_change(change: float | None, locale: str = "nl-NL") -> str:
    """0.123 → ``+12%``, -0.47 → ``-47%`` (whole percents)."""
    if change is None:
        return "–"
    pct = round_half_away(change * 100, 0)
    sign = "+" if pct > 0 else "-" if pct < 0 else ""
    return LOCALES[locale][3].format(sign + digits(abs(pct), 0, locale))
