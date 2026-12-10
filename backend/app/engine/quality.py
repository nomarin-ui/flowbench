"""Data quality: checks, scores and suggested fixes for the output of one or more steps.

Everything is calculated where the data lives, in few queries per step:

1. **Profile query** (one aggregate query per step): row and value counts, empties, distinct
   counts, negatives, approximate quartiles, odd dates, spaces, date order of every pair of date
   columns. Most checks get their numbers here.
2. **Detail query** (one aggregate query per step, only when needed): checks that need a window
   (repeated values, duplicate rows), the quartile fences (far-out numbers) or another step
   (date order and missing references across steps).
3. Small extra queries only when needed: the spellings of a column that has values written in
   several ways, and the heat-map cell of a column that has two problems in one dimension.

Checks per dimension (ids are columns named ``id`` or ``*_id``):

- **Completeness**: empty values (NULL, or text that is empty or only spaces).
- **Uniqueness**: exact duplicate rows; repeated ids (an id column that is at least 99 %
  distinct); repeated identifiers (text named like email, phone, code, sku, ``*_number``, at
  least 90 % distinct, 20 or more values).
- **Validity**: negative numbers where at least 95 % are 0 or more; percentages outside 0–100 %
  (fractions: named like discount/rate/percent with at least 90 % of the values between 0 and 1,
  or decimals with at least 99 % between 0 and 1); far-out numbers beyond Q1 − 3 × IQR or
  Q3 + 3 × IQR (approximate quartiles), only if at most 1 % of the values; dates in the future or
  before 1900; text that starts or ends with a space.
- **Consistency**: date order within a row (when at least 98 % of rows have A ≤ B, the rest
  contradict it); date order across steps linked by an id that is unique in one of them (e.g. an
  order before its customer's signup), same 98 % rule; ids missing from the step they refer to
  (when at least 98 % are found); the same category written in several ways ("North", "north ").

A value is counted once per dimension: a percentage outside 0–100 % is not also a negative or a
far-out number.

Score (see ``score``): the score is the weakest of the four areas; each area loses points for
how bad its worst problem is and for how much of the data is affected. Per dimension: 100 − the
points of its most severe issue (high 15, medium 5, low 1) − the percentage of checked values
(rows × checked columns) with a problem of that dimension. Overall: the lowest dimension score.
Never below 0. Bands: 90 or more good, 70–89 needs attention, below 70 poor. Issues accepted as
expected don't count.
"""

from __future__ import annotations

import datetime as dt
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from sqlglot import exp

from app.engine.columns import quoted
from app.engine.compiler import build_query
from app.engine.numbers import digits, format_value
from app.engine.planner import Plan
from app.engine.workflow import split_ref, step_inputs
from app.targets.base import Column, ExecutionTarget

DIMENSIONS = ("completeness", "uniqueness", "validity", "consistency")
POINTS = {"high": 15.0, "medium": 5.0, "low": 1.0}  # score points an issue costs
WEIGHT = {"high": 3, "medium": 2, "low": 1}  # impact = affected rows × weight
GOOD, ATTENTION = 90.0, 70.0

NUMBERS = ("integer", "decimal", "double")
DATES = ("date", "timestamp")
MIN_VALUES = 20  # fewer values than this: too few to call something "usual"
POSITIVE_SHARE = 0.95
FRACTION_NAMED_SHARE = 0.90
FRACTION_SHARE = 0.99
UNIQUE_ID_SHARE = 0.99
UNIQUE_SHARE = 0.90
FAR = 3.0
RARE = 0.01
ORDER_SHARE = 0.98
FOUND_SHARE = 0.98
MAX_SPELLINGS = 50  # text columns with at most this many values are checked for spellings
MAX_DATE_COLUMNS = 10  # date pairs are checked among the first 10 date columns

FRACTION_NAME = re.compile(r"discount|rate|pct|percent|share|ratio", re.IGNORECASE)
IDENTIFIER_NAME = re.compile(
    r"(^|_)(email|e_mail|mail|phone|code|sku|iban|number|nr)($|_)", re.IGNORECASE
)
ALL_COLUMNS = "*"  # the heat-map row of checks on whole rows (duplicate rows)

KINDS: dict[str, tuple[str, str]] = {  # kind: (dimension, title)
    "empty": ("completeness", "Empty values"),
    "duplicate_rows": ("uniqueness", "Duplicate rows"),
    "repeated_id": ("uniqueness", "Repeated ids"),
    "repeated_identifier": ("uniqueness", "Repeated values"),
    "negative": ("validity", "Negative numbers"),
    "percent_range": ("validity", "Percentages outside 0–100%"),
    "far_out": ("validity", "Far-out numbers"),
    "date_range": ("validity", "Dates in the future or before 1900"),
    "spaces": ("validity", "Spaces around text"),
    "date_order": ("consistency", "Dates in the wrong order"),
    "reference_date_order": ("consistency", "Dates in the wrong order across steps"),
    "missing_reference": ("consistency", "Missing references"),
    "spelling": ("consistency", "Same value written differently"),
}
FIXED_SEVERITY = {
    "duplicate_rows": "high",
    "repeated_id": "high",
    "repeated_identifier": "high",
    "negative": "high",
    "percent_range": "high",
    "far_out": "medium",
    "date_range": "medium",
    "spaces": "low",
    "date_order": "high",
    "reference_date_order": "high",
    "missing_reference": "high",
    "spelling": "medium",
}
SOURCE_ADVICE = {
    "empty": "Fill in the missing values where the data is entered, or make the field required.",
    "duplicate_rows": "Find out why rows are loaded twice (often a repeated import) and remove "
    "the copies.",
    "repeated_id": "Ids must be unique: find out why the same id is given out twice.",
    "repeated_identifier": "The same {column} appears on several rows, which usually means one "
    "record was entered twice. Merge the duplicates and keep one.",
    "negative": "Check the negative values: correct them, or confirm they are allowed (e.g. "
    "returns).",
    "percent_range": "Percentages must be between 0 and 100%: correct the values outside that "
    "range (e.g. 150 entered as 1.50).",
    "far_out": "Check whether these values are real or typing errors (an extra zero, a wrong "
    "unit).",
    "date_range": "Correct the dates; a date in the future or before 1900 is usually a typing "
    "error or a placeholder.",
    "spaces": "Remove the spaces around the values where they are entered or imported.",
    "date_order": "Correct the dates: {first} should not come after {second}.",
    "reference_date_order": "Correct the dates: {first} should not come before {second} of the "
    "{key} it refers to.",
    "missing_reference": "Add the missing {key} values to {other}, or correct the references.",
    "spelling": "Use one spelling for each value, e.g. a fixed list to choose from.",
}


# ---------------------------------------------------------------- results


@dataclass
class Issue:
    id: str  # kind:columns, the same in every run (e.g. "negative:quantity")
    kind: str
    dimension: str
    columns: list[str]
    severity: str  # high, medium, low
    affected: int  # rows
    rows: int
    title: str
    explanation: str  # plain language, with the numbers
    fix: dict[str, Any] | None  # a step config (without its input) that fixes it in a workflow
    fix_note: str  # what the fix step does, or why there is none
    source_advice: str  # for the data owner
    predicate: exp.Expression = field(repr=False)  # the affected rows, over ``Profiled.source``

    @property
    def share(self) -> float:
        return self.affected / self.rows if self.rows else 0.0

    @property
    def impact(self) -> int:
        return self.affected * WEIGHT[self.severity]

    @property
    def penalty(self) -> float:
        return POINTS[self.severity] + 100 * self.share


@dataclass
class CheckResult:
    """A check that ran: passed (0 rows), found an issue, or found something not reported."""

    id: str
    kind: str
    dimension: str
    columns: list[str]
    affected: int
    status: str  # passed, issue, not_reported
    note: str = ""


@dataclass
class Cell:
    column: str  # ALL_COLUMNS for whole-row checks
    dimension: str
    checked: bool
    affected: int = 0
    severity: str | None = None  # the highest severity of the issues in this cell
    accepted: bool = False  # it has an issue that is accepted as expected (not counted)


@dataclass
class DimensionScore:
    name: str
    checked: bool
    score: float | None
    band: str | None
    points: float  # of its most severe issue
    worst: str | None  # that issue's id
    affected_values: int  # values with a problem (sum of the heat-map cells)
    checked_values: int  # rows × checked columns
    issues: list[str]  # ids, accepted ones left out


@dataclass
class QualityReport:
    step: str
    source: str  # the table for an Input step, else the step name
    rows: int
    score: float
    band: str
    dimensions: list[DimensionScore]
    issues: list[Issue]  # by impact, highest first
    checks: list[CheckResult]
    cells: list[Cell]
    accepted: list[str] = field(default_factory=list)  # accepted issue ids that were found
    unused_accepted: list[str] = field(default_factory=list)  # match no check any more


# ---------------------------------------------------------------- score


def band(score: float) -> str:
    return "good" if score >= GOOD else "attention" if score >= ATTENTION else "poor"


EXPLANATION = (
    "The score is the weakest of the four areas; each area loses points for how bad its worst "
    "problem is and for how much of the data is affected."
)


def score(issues: list[Issue], cells: list[Cell], rows: int) -> tuple[float, list[DimensionScore]]:
    """Overall score and the score per dimension, from the issues that count (not accepted)
    and the heat-map cells (which count only those issues)."""
    dimensions = []
    for name in DIMENSIONS:
        mine = [i for i in issues if i.dimension == name]
        checked = [c for c in cells if c.dimension == name and c.checked]
        affected = sum(c.affected for c in checked)
        values = rows * len(checked)
        worst = max(mine, key=lambda i: (POINTS[i.severity], i.impact), default=None)
        points = POINTS[worst.severity] if worst else 0.0
        value = max(0.0, 100 - points - (100 * affected / values if values else 0.0))
        dimensions.append(
            DimensionScore(
                name,
                bool(checked),
                round(value, 1) if checked else None,
                band(value) if checked else None,
                points,
                worst.id if worst else None,
                affected,
                values,
                [i.id for i in mine],
            )
        )
    scores = [d.score for d in dimensions if d.score is not None]
    return (min(scores) if scores else 100.0), dimensions


# ---------------------------------------------------------------- queries


class Step:
    """One step output being checked, and how to query it."""

    def __init__(self, plan: Plan, ref: str, target: ExecutionTarget, timeout_s: float) -> None:
        self.plan, self.ref, self.target, self.timeout_s = plan, ref, target, timeout_s
        step, _, port = ref.partition(".")
        self.name = step
        step_plan = plan.steps[step]
        port = port or next(iter(step_plan.outputs))
        self.columns = [c for c in step_plan.outputs[port] if c.type != "unknown"]
        config = plan.checked.steps[step]
        self.source = getattr(config, "table", None) if step_plan.tool == "input" else None
        self.source = self.source or step

    def select(
        self,
        projections: list[exp.Expression],
        *,
        helpers: list[exp.Expression] | None = None,
        joins: list[tuple[exp.Expression, exp.Expression]] | None = None,
        where: exp.Expression | None = None,
        order: list[exp.Expression] | None = None,
        limit: int | None = None,
    ) -> exp.Select:
        """``SELECT projections FROM (the step's rows plus helper columns) AS _src``."""
        base = build_query(self.plan, self.ref)
        ctes = base.args.get("with")
        base.set("with", None)
        base.set("order", None)
        source: exp.Expression = base.subquery("_rows")
        if helpers or joins:
            inner = exp.select(exp.Column(this=exp.Star(), table=exp.to_identifier("_rows")))
            inner = inner.select(*(helpers or []), append=True).from_(source)
            for table, condition in joins or []:
                inner = inner.join(table, on=condition, join_type="left")
            source = inner.subquery("_src")
        else:
            source = base.subquery("_src")
        query = exp.select(*projections).from_(source)
        if where is not None:
            query = query.where(where)
        if order:
            query = query.order_by(*order)
        if limit is not None:
            query = query.limit(limit)
        query.set("with", ctes)
        return query

    def run(self, query: exp.Select, max_rows: int = 1) -> list[tuple[Any, ...]]:
        sql = query.sql(dialect=self.target.dialect)
        return self.target.execute(sql, max_rows, self.timeout_s).rows

    def full_query(self) -> exp.Select:
        return build_query(self.plan, self.ref)


class Projections:
    """Collects named aggregate expressions and reads them back by name."""

    def __init__(self) -> None:
        self.expressions: list[exp.Expression] = []
        self.slots: dict[str, int] = {}
        self.values: dict[str, Any] = {}

    def add(self, key: str, expression: exp.Expression) -> None:
        if key not in self.slots:
            self.slots[key] = len(self.expressions)
            self.expressions.append(expression)

    def read(self, row: tuple[Any, ...]) -> None:
        self.values = {key: row[slot] for key, slot in self.slots.items()}

    def __getitem__(self, key: str) -> Any:
        return self.values[key]


def count_if(condition: exp.Expression) -> exp.Expression:
    return exp.Sum(
        this=exp.Case(ifs=[exp.If(this=condition, true=exp.convert(1))], default=exp.convert(0))
    )


def is_null(e: exp.Expression) -> exp.Expression:
    return exp.Is(this=e.copy(), expression=exp.Null())


def not_null(e: exp.Expression) -> exp.Expression:
    return exp.Not(this=is_null(e))


def as_date(e: exp.Expression) -> exp.Expression:
    return exp.cast(e.copy(), exp.DataType.build("date"))


def date_literal(day: dt.date) -> exp.Expression:
    return exp.cast(exp.Literal.string(day.isoformat()), exp.DataType.build("date"))


def trim(e: exp.Expression) -> exp.Expression:
    return exp.Trim(this=e.copy())


def is_id(column: str) -> bool:
    lowered = column.lower()
    return lowered == "id" or lowered.endswith("_id")


def empty_condition(column: Column) -> exp.Expression:
    c = quoted(column.name)
    if column.type == "string":
        return exp.or_(is_null(c), trim(c).eq(exp.Literal.string("")))
    return is_null(c)


# ---------------------------------------------------------------- text


class Words:
    def __init__(self, locale: str) -> None:
        self.locale = locale

    def n(self, value: float) -> str:
        return digits(value, 0, self.locale)

    def num(self, value: Any) -> str:
        if value is None:
            return "empty"
        if isinstance(value, dt.date):
            return value.isoformat()
        return format_value(value, "number", self.locale)

    def pct(self, share: float) -> str:
        if 0 < share < 0.001:
            return "less than " + format_value(0.001, "percent", self.locale)
        if share > 0.999 and share < 1:
            return "more than " + format_value(0.999, "percent", self.locale)
        return format_value(share, "percent", self.locale)

    def rows(self, n: int) -> str:
        return f"{self.n(n)} row" if n == 1 else f"{self.n(n)} rows"


def article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


def ident(name: str) -> str:
    """A column name as written in a fix expression."""
    return name if re.fullmatch(r"[a-z_][a-z0-9_]*", name) else '"' + name.replace('"', '""') + '"'


def sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


# ---------------------------------------------------------------- the checks


@dataclass
class Candidate:
    """A check that applies to this step, before its rows are counted."""

    kind: str
    columns: list[str]
    predicate: exp.Expression
    known: int | None = None  # affected rows, when the profile query already counted them
    details: dict[str, Any] = field(default_factory=dict)
    key: str = ""  # the slot name of its count in the detail query

    @property
    def id(self) -> str:
        return f"{self.kind}:{','.join(self.columns)}"


@dataclass
class Link:
    """This step refers to another step by an id that is unique there (orders → customers)."""

    other: Step
    key: str  # column name in this step
    other_key: str
    dates: list[tuple[str, str]]  # (date column here, date column there)
    alias: str


class Profiled:
    """Profile of one step: the profile query, then the candidate checks."""

    def __init__(self, step: Step, today: dt.date) -> None:
        self.step, self.today = step, today
        self.p = Projections()
        self.candidates: list[Candidate] = []
        self.helpers: list[exp.Expression] = []  # window columns for the detail query
        self.links: list[Link] = []
        self.rows = 0
        self.notes: list[CheckResult] = []

    # --- profile query

    def profile(self) -> None:
        p, today = self.p, self.today
        p.add("rows", exp.Count(this=exp.Star()))
        for column in self.step.columns:
            c, n = quoted(column.name), column.name
            p.add(f"n:{n}", exp.Count(this=c.copy()))
            if column.type == "string":
                p.add(f"blank:{n}", count_if(trim(c).eq(exp.Literal.string(""))))
                spaced = exp.and_(c.copy().neq(trim(c)), trim(c).neq(exp.Literal.string("")))
                p.add(f"spaces:{n}", count_if(spaced))
                p.add(
                    f"spaces_ex:{n}",
                    exp.Min(this=exp.Case(ifs=[exp.If(this=spaced.copy(), true=c.copy())])),
                )
                p.add(
                    f"norm:{n}", exp.Count(this=exp.Distinct(expressions=[exp.Lower(this=trim(c))]))
                )
            if column.type in ("string", "integer"):
                p.add(f"distinct:{n}", exp.Count(this=exp.Distinct(expressions=[c.copy()])))
            if column.type in NUMBERS and not is_id(n):
                p.add(f"neg:{n}", count_if(c.copy() < 0))
                p.add(
                    f"in01:{n}",
                    count_if(exp.Between(this=c.copy(), low=exp.convert(0), high=exp.convert(1))),
                )
                p.add(f"min:{n}", exp.Min(this=c.copy()))
                p.add(f"max:{n}", exp.Max(this=c.copy()))
                for q, at in (("q1", 0.25), ("q3", 0.75)):
                    p.add(f"{q}:{n}", exp.ApproxQuantile(this=c.copy(), quantile=exp.convert(at)))
            if column.type in DATES:
                day = as_date(c)
                p.add(f"future:{n}", count_if(day > date_literal(today)))
                p.add(f"old:{n}", count_if(day.copy() < date_literal(dt.date(1900, 1, 1))))
                p.add(f"dmin:{n}", exp.Min(this=day.copy()))
                p.add(f"dmax:{n}", exp.Max(this=day.copy()))
        for a, b in self.date_pairs():
            ca, cb = quoted(a), quoted(b)
            p.add(f"both:{a}|{b}", count_if(exp.and_(not_null(ca), not_null(cb))))
            p.add(f"lt:{a}|{b}", count_if(ca.copy() < cb.copy()))
            p.add(f"gt:{a}|{b}", count_if(ca.copy() > cb.copy()))
        (row,) = self.step.run(self.step.select(p.expressions))
        p.read(row)
        self.rows = p["rows"]

    def date_pairs(self) -> list[tuple[str, str]]:
        dates = [c.name for c in self.step.columns if c.type in DATES][:MAX_DATE_COLUMNS]
        return [(a, b) for i, a in enumerate(dates) for b in dates[i + 1 :]]

    def column(self, name: str) -> Column:
        return next(c for c in self.step.columns if c.name == name)

    def unique_key(self, name: str) -> bool:
        """Every row has a different, non-empty value."""
        key = f"distinct:{name}"
        return key in self.p.slots and self.p[key] == self.p[f"n:{name}"] == self.rows > 0

    # --- candidates

    def decide(self, peers: list[Profiled]) -> None:
        p = self.p
        order_by = next((c.name for c in self.step.columns if is_id(c.name)), None)
        for column in self.step.columns:
            n, c = column.name, quoted(column.name)
            values = p[f"n:{n}"]
            blank = (p[f"blank:{n}"] or 0) if column.type == "string" else 0
            empty = self.rows - values + blank
            self.add(Candidate("empty", [n], empty_condition(column), known=empty))
            values -= blank
            validity: list[exp.Expression] = []
            if column.type in NUMBERS and not is_id(n) and values >= MIN_VALUES:
                validity += self.number_checks(column, values)
            if column.type in DATES:
                bad = exp.or_(
                    as_date(c) > date_literal(self.today),
                    as_date(c) < date_literal(dt.date(1900, 1, 1)),
                )
                self.add(
                    Candidate(
                        "date_range",
                        [n],
                        bad,
                        known=p[f"future:{n}"] + p[f"old:{n}"],
                        details={
                            "future": p[f"future:{n}"],
                            "old": p[f"old:{n}"],
                            "latest": p[f"dmax:{n}"],
                            "earliest": p[f"dmin:{n}"],
                        },
                    )
                )
            if column.type == "string":
                spaced = exp.and_(c.copy().neq(trim(c)), trim(c).neq(exp.Literal.string("")))
                self.add(
                    Candidate(
                        "spaces",
                        [n],
                        spaced,
                        known=p[f"spaces:{n}"],
                        details={"example": p[f"spaces_ex:{n}"]},
                    )
                )
            if f"distinct:{n}" in p.slots and values >= MIN_VALUES:
                self.repeat_check(column, values, order_by)
        if self.step.columns and any(self.unique_key(c.name) for c in self.step.columns):
            # A column with a different value on every row: no two rows can be equal.
            self.add(Candidate("duplicate_rows", [ALL_COLUMNS], exp.false(), known=0))
        elif self.step.columns:
            rn = exp.Window(
                this=exp.RowNumber(), partition_by=[quoted(c.name) for c in self.step.columns]
            )
            alias = self.helper(rn)
            self.add(Candidate("duplicate_rows", [ALL_COLUMNS], exp.column(alias) > 1))
        self.date_order_checks()
        self.link_checks(peers)

    def add(self, candidate: Candidate) -> None:
        self.candidates.append(candidate)

    def helper(self, expression: exp.Expression) -> str:
        alias = f"_q{len(self.helpers)}"
        self.helpers.append(exp.alias_(expression, alias))
        return alias

    def number_checks(self, column: Column, values: int) -> list[exp.Expression]:
        p, n, c = self.p, column.name, quoted(column.name)
        in01 = p[f"in01:{n}"] / values
        fraction = (FRACTION_NAME.search(n) is not None and in01 >= FRACTION_NAMED_SHARE) or (
            column.type in ("decimal", "double") and in01 >= FRACTION_SHARE
        )
        flagged: list[exp.Expression] = []
        if fraction:
            bad = exp.or_(c.copy() < 0, c.copy() > 1)
            out = values - p[f"in01:{n}"]
            self.add(
                Candidate(
                    "percent_range",
                    [n],
                    bad,
                    known=out,
                    details={"lowest": p[f"min:{n}"], "highest": p[f"max:{n}"]},
                )
            )
            flagged.append(bad)
        elif p[f"neg:{n}"] <= (1 - POSITIVE_SHARE) * values:
            bad = c.copy() < 0
            self.add(
                Candidate(
                    "negative",
                    [n],
                    bad,
                    known=p[f"neg:{n}"],
                    details={"lowest": p[f"min:{n}"], "share": 1 - p[f"neg:{n}"] / values},
                )
            )
            flagged.append(bad)
        q1, q3 = p[f"q1:{n}"], p[f"q3:{n}"]
        if q1 is not None and q3 is not None and float(q3) > float(q1):
            spread = float(q3) - float(q1)
            low, high = float(q1) - FAR * spread, float(q3) + FAR * spread
            far = exp.or_(c.copy() < exp.convert(low), c.copy() > exp.convert(high))
            if flagged:
                far = exp.and_(far, exp.Not(this=exp.Paren(this=exp.or_(*flagged))))
            self.add(
                Candidate("far_out", [n], far, details={"low": low, "high": high, "values": values})
            )
        return flagged

    def repeat_check(self, column: Column, values: int, order_by: str | None) -> None:
        n = column.name
        distinct = self.p[f"distinct:{n}"]
        share = distinct / values
        if is_id(n) and share >= UNIQUE_ID_SHARE:
            kind = "repeated_id"
        elif column.type == "string" and IDENTIFIER_NAME.search(n) and share >= UNIQUE_SHARE:
            kind = "repeated_identifier"
        else:
            return
        order = order_by if order_by and order_by != n else n
        details = {"distinct": distinct, "values": values, "order": order}
        if distinct >= values:  # every value differs: nothing to count
            self.add(Candidate(kind, [n], exp.false(), known=0, details=details))
            return
        rn = exp.Window(
            this=exp.RowNumber(),
            partition_by=[quoted(n)],
            order=exp.Order(expressions=[exp.Ordered(this=quoted(order))]),
        )
        alias = self.helper(rn)
        predicate = exp.and_(not_null(quoted(n)), exp.column(alias) > 1)
        self.add(
            Candidate(
                kind,
                [n],
                predicate,
                details=details,
            )
        )

    def date_order_checks(self) -> None:
        p = self.p
        for a, b in self.date_pairs():
            both, lt, gt = p[f"both:{a}|{b}"], p[f"lt:{a}|{b}"], p[f"gt:{a}|{b}"]
            if both < MIN_VALUES:
                continue
            if (both - gt) / both >= ORDER_SHARE:  # a on or before b
                first, second, wrong = a, b, gt
            elif (both - lt) / both >= ORDER_SHARE:
                first, second, wrong = b, a, lt
            else:
                continue
            predicate = quoted(first) > quoted(second)
            self.add(
                Candidate(
                    "date_order", [first, second], predicate, known=wrong, details={"both": both}
                )
            )

    def link_checks(self, peers: list[Profiled]) -> None:
        mine = {c.name.lower(): c for c in self.step.columns}
        for other in peers:
            if other is self:
                continue
            theirs = {c.name.lower(): c for c in other.step.columns}
            for lowered, column in mine.items():
                if not is_id(column.name) or lowered not in theirs:
                    continue
                other_key = theirs[lowered].name
                if not other.unique_key(other_key) or self.unique_key(column.name):
                    continue
                dates = [
                    (a.name, b.name)
                    for a in self.step.columns
                    if a.type in DATES
                    for b in other.step.columns
                    if b.type in DATES and b.name.lower() not in mine
                ][:MAX_DATE_COLUMNS]
                self.links.append(
                    Link(other.step, column.name, other_key, dates, f"_r{len(self.links)}")
                )

    # --- detail query

    def joins(self) -> list[tuple[exp.Expression, exp.Expression]]:
        joins = []
        for link in self.links:
            columns = [
                exp.alias_(quoted(link.other_key), "_k"),
                exp.alias_(exp.convert(1), "_found"),
            ]
            columns += [exp.alias_(quoted(b), f"_d{i}") for i, (_, b) in enumerate(link.dates)]
            other = exp.select(*columns).from_(link.other.full_query().subquery("_o"))
            table = other.subquery(link.alias)
            condition = exp.column(link.key, table="_rows", quoted=True).eq(
                exp.column("_k", table=link.alias)
            )
            joins.append((table, condition))
        return joins

    def link_columns(self) -> list[exp.Expression]:
        columns = []
        for link in self.links:
            columns.append(
                exp.alias_(exp.column("_found", table=link.alias), f"{link.alias}_found")
            )
            columns += [
                exp.alias_(exp.column(f"_d{i}", table=link.alias), f"{link.alias}_d{i}")
                for i in range(len(link.dates))
            ]
        return columns

    def detail(self) -> None:
        """Count what the profile query couldn't, and decide the checks across steps."""
        p = Projections()
        for candidate in self.candidates:
            if candidate.known is None:
                candidate.key = f"c:{candidate.id}"
                p.add(candidate.key, count_if(candidate.predicate))
        for link in self.links:
            key = quoted(link.key)
            found = exp.column(f"{link.alias}_found")
            p.add(f"{link.alias}:refs", count_if(not_null(key)))
            p.add(f"{link.alias}:missing", count_if(exp.and_(not_null(key), is_null(found))))
            for i, (a, _) in enumerate(link.dates):
                b = exp.column(f"{link.alias}_d{i}")
                p.add(f"{link.alias}:both{i}", count_if(exp.and_(not_null(quoted(a)), not_null(b))))
                p.add(f"{link.alias}:lt{i}", count_if(quoted(a) < b.copy()))
                p.add(f"{link.alias}:gt{i}", count_if(quoted(a) > b.copy()))
        if p.expressions:
            query = self.step.select(
                p.expressions, helpers=self.helpers + self.link_columns(), joins=self.joins()
            )
            (row,) = self.step.run(query)
            p.read(row)
        for candidate in self.candidates:
            if candidate.known is None:
                candidate.known = p[candidate.key] or 0
        for link in self.links:
            self.decide_link(link, p)
        self.spelling_checks()

    def decide_link(self, link: Link, p: Projections) -> None:
        refs, missing = p[f"{link.alias}:refs"], p[f"{link.alias}:missing"]
        found = exp.column(f"{link.alias}_found")
        if refs >= MIN_VALUES and (refs - missing) / refs >= FOUND_SHARE:
            predicate = exp.and_(not_null(quoted(link.key)), is_null(found))
            self.add(
                Candidate(
                    "missing_reference",
                    [link.key],
                    predicate,
                    known=missing,
                    details={"other": link.other.name, "refs": refs},
                )
            )
        for i, (a, b) in enumerate(link.dates):
            both = p[f"{link.alias}:both{i}"]
            lt, gt = p[f"{link.alias}:lt{i}"], p[f"{link.alias}:gt{i}"]
            if both < MIN_VALUES:
                continue
            theirs = exp.column(f"{link.alias}_d{i}")
            if (both - lt) / both >= ORDER_SHARE:  # ours on or after theirs
                predicate, wrong, relation = quoted(a) < theirs, lt, "before"
            elif (both - gt) / both >= ORDER_SHARE:
                predicate, wrong, relation = quoted(a) > theirs, gt, "after"
            else:
                continue
            self.add(
                Candidate(
                    "reference_date_order",
                    [a, link.key],
                    predicate,
                    known=wrong,
                    details={
                        "other": link.other.name,
                        "other_date": b,
                        "relation": relation,
                        "both": both,
                    },
                )
            )

    def spelling_checks(self) -> None:
        for column in self.step.columns:
            n = column.name
            if column.type != "string":
                continue
            distinct, norm = self.p[f"distinct:{n}"], self.p[f"norm:{n}"]
            if not (0 < norm < distinct <= MAX_SPELLINGS):
                continue
            c = quoted(n)
            query = self.step.select([c, exp.Count(this=exp.Star())])
            query = query.where(not_null(c)).group_by(c.copy())
            groups: dict[str, list[tuple[str, int]]] = {}
            for value, count in self.step.run(query, MAX_SPELLINGS + 1):
                if value.strip():
                    groups.setdefault(value.strip().lower(), []).append((value, count))
            mapping: dict[str, str] = {}
            for spellings in groups.values():
                if len(spellings) > 1:
                    best = max(spellings, key=lambda s: (s[1], s[0] == s[0].strip(), s[0]))[0]
                    mapping |= {value: best for value, _ in spellings if value != best}
            if not mapping:
                continue
            affected = sum(
                count
                for spellings in groups.values()
                for value, count in spellings
                if value in mapping
            )
            predicate = c.isin(*(exp.Literal.string(v) for v in sorted(mapping)))
            self.add(
                Candidate("spelling", [n], predicate, known=affected, details={"mapping": mapping})
            )


# ---------------------------------------------------------------- issues, fixes and text


def describe(candidate: Candidate, step: Profiled, words: Words) -> Issue:
    kind, d = candidate.kind, candidate.details
    rows, affected = step.rows, candidate.known or 0
    dimension, title = KINDS[kind]
    cols = candidate.columns
    col = cols[0]
    share = affected / rows if rows else 0.0
    if kind == "empty":
        severity = "high" if is_id(col) or share >= 0.10 else "medium" if share >= 0.01 else "low"
        text = f"{words.rows(affected)} of {words.n(rows)} ({words.pct(share)}) have no {col}."
    else:
        severity = FIXED_SEVERITY[kind]
    if kind == "duplicate_rows":
        text = f"{words.rows(affected)} ({words.pct(share)}) are exact copies of an earlier row."
    elif kind in ("repeated_id", "repeated_identifier"):
        text = (
            f"{words.rows(affected)} repeat {article(col)} {col} that an earlier row has "
            f"({words.n(d['values'])} values, {words.n(d['distinct'])} different)."
        )
    elif kind == "negative":
        text = (
            f"{words.rows(affected)} have a negative {col} (lowest {words.num(d['lowest'])}); "
            f"{words.pct(d['share'])} of the values are 0 or more."
        )
    elif kind == "percent_range":
        text = (
            f"{words.rows(affected)} have {article(col)} {col} outside 0–100% (lowest "
            f"{format_value(d['lowest'], 'percent', words.locale)}, highest "
            f"{format_value(d['highest'], 'percent', words.locale)})."
        )
    elif kind == "far_out":
        text = (
            f"{words.rows(affected)} have {article(col)} {col} far outside the usual range (below "
            f"{words.num(d['low'])} or above {words.num(d['high'])})."
        )
    elif kind == "date_range":
        parts = []
        if d["future"]:
            parts.append(f"{words.n(d['future'])} in the future (latest {words.num(d['latest'])})")
        if d["old"]:
            parts.append(f"{words.n(d['old'])} before 1900 (earliest {words.num(d['earliest'])})")
        text = f"{words.rows(affected)} have an odd {col}: {' and '.join(parts)}."
    elif kind == "spaces":
        text = (
            f"{words.rows(affected)} have {article(col)} {col} that starts or ends with a space "
            f"(e.g. '{d['example']}')."
        )
    elif kind == "date_order":
        text = (
            f"{words.rows(affected)} have {cols[0]} after {cols[1]}; "
            f"{words.pct(1 - affected / d['both'])} of the rows have it on or before."
        )
    elif kind == "reference_date_order":
        opposite = "on or after" if d["relation"] == "before" else "on or before"
        text = (
            f"{words.rows(affected)} have {cols[0]} {d['relation']} the {d['other_date']} of "
            f"their {cols[1]} in {d['other']}; {words.pct(1 - affected / d['both'])} of the "
            f"rows have it {opposite}."
        )
    elif kind == "missing_reference":
        text = (
            f"{words.rows(affected)} have {article(col)} {col} that isn't in {d['other']}; "
            f"{words.pct(1 - affected / d['refs'])} of the {col} values are found."
        )
    elif kind == "spelling":
        examples = ", ".join(f"'{a}' for '{b}'" for a, b in list(d["mapping"].items())[:3])
        text = (
            f"{words.rows(affected)} write {col} differently from its most common spelling "
            f"({examples})."
        )
    fix, note = suggest_fix(candidate, step)
    advice = SOURCE_ADVICE[kind].format(
        column=col,
        first=cols[0],
        second=cols[-1] if len(cols) > 1 else col,
        key=cols[-1],
        other=d.get("other", ""),
    )
    if kind == "reference_date_order":
        advice = SOURCE_ADVICE[kind].format(first=cols[0], second=d["other_date"], key=cols[1])
    return Issue(
        candidate.id,
        kind,
        dimension,
        cols,
        severity,
        affected,
        rows,
        title,
        text,
        fix,
        note,
        advice,
        candidate.predicate,
    )


def suggest_fix(candidate: Candidate, step: Profiled) -> tuple[dict[str, Any] | None, str]:
    """A step config that fixes the issue in the workflow (its input is added when it is
    inserted), and what it does; or None and why there is none."""
    kind, cols, d = candidate.kind, candidate.columns, candidate.details
    name = ident(cols[0])
    if kind == "empty":
        column = step.column(cols[0])
        if column.type == "string" and not is_id(cols[0]):
            expression = f"COALESCE(NULLIF(TRIM({name}), ''), 'Unknown')"
            return (
                {"tool": "formula", "set": {cols[0]: expression}},
                f"A Formula that writes 'Unknown' where {cols[0]} is empty.",
            )
        return (
            {"tool": "filter", "where": f"{name} IS NOT NULL"},
            f"A Filter that keeps only rows with a {cols[0]}.",
        )
    if kind == "negative":
        return (
            {"tool": "filter", "where": f"{name} >= 0 OR {name} IS NULL"},
            f"A Filter that removes the rows with a negative {cols[0]}.",
        )
    if kind == "percent_range":
        return (
            {"tool": "filter", "where": f"{name} BETWEEN 0 AND 1 OR {name} IS NULL"},
            f"A Filter that removes the rows with a {cols[0]} outside 0–100%.",
        )
    if kind == "date_range":
        today = step.today.isoformat()
        where = f"{name} BETWEEN DATE '1900-01-01' AND DATE '{today}' OR {name} IS NULL"
        return (
            {"tool": "filter", "where": where},
            f"A Filter that removes the rows with a {cols[0]} in the future or before 1900.",
        )
    if kind == "spaces":
        return (
            {"tool": "formula", "set": {cols[0]: f"TRIM({name})"}},
            f"A Formula that removes the spaces around {cols[0]}.",
        )
    if kind == "spelling":
        cases = " ".join(
            f"WHEN {name} = {sql_text(a)} THEN {sql_text(b)}"
            for a, b in sorted(d["mapping"].items())
        )
        return (
            {"tool": "formula", "set": {cols[0]: f"CASE {cases} ELSE {name} END"}},
            f"A Formula that writes every {cols[0]} in its most common spelling.",
        )
    if kind == "date_order":
        a, b = ident(cols[0]), ident(cols[1])
        return (
            {"tool": "filter", "where": f"{a} <= {b} OR {a} IS NULL OR {b} IS NULL"},
            f"A Filter that removes the rows with {cols[0]} after {cols[1]}.",
        )
    if kind == "duplicate_rows":
        keys = [c.name for c in step.step.columns]
        return (
            {"tool": "unique", "keys": keys, "keep": "first"},
            "A Unique step that keeps one of each set of identical rows.",
        )
    if kind in ("repeated_id", "repeated_identifier"):
        fix = {
            "tool": "unique",
            "keys": [cols[0]],
            "keep": "first",
            "order_by": {d["order"]: "asc"},
        }
        note = (
            f"A Unique step that keeps the first row (lowest {d['order']}) per {cols[0]}. "
            "Rows elsewhere that refer to a removed row no longer match it; fixing this at "
            "the source is better."
        )
        return fix, note
    if kind == "far_out":
        return None, "No automatic fix: these values may be real. Check them first."
    if kind == "reference_date_order":
        return None, "No automatic fix: it needs the other step. Fix it at the source."
    return None, "No automatic fix: the missing rows have to be added at the source."


# ---------------------------------------------------------------- report


def quality_reports(
    plan: Plan,
    refs: list[str],
    target: ExecutionTarget,
    *,
    timeout_s: float,
    locale: str = "nl-NL",
    today: dt.date | None = None,
    accepted: frozenset[str] | None = None,
) -> list[QualityReport]:
    """The data-quality report of each step output in ``refs``. The steps are each other's
    peers: an id in one that is unique in another links them (date order, missing ids).
    Accepted issues come from each step's ``quality.accept`` (or ``accepted`` for all)."""
    return [
        report
        for _, report in run_quality(
            plan,
            refs,
            target,
            timeout_s=timeout_s,
            locale=locale,
            today=today,
            accepted=accepted,
        )
    ]


def run_quality(
    plan: Plan,
    refs: list[str],
    target: ExecutionTarget,
    *,
    timeout_s: float,
    locale: str = "nl-NL",
    today: dt.date | None = None,
    accepted: frozenset[str] | None = None,
) -> list[tuple[Profiled, QualityReport]]:
    """``quality_reports``, keeping each step's profile (to fetch the affected rows later)."""
    today = today or dt.date.today()
    steps = [Profiled(Step(plan, ref, target, timeout_s), today) for ref in refs]
    accepts = [accepted if accepted is not None else accepted_in(plan, s.step.name) for s in steps]
    with ThreadPoolExecutor(max(1, getattr(target, "max_parallel", 1))) as pool:
        list(pool.map(Profiled.profile, steps))
        for step in steps:
            step.decide(steps)
        list(pool.map(Profiled.detail, steps))
        reports = list(pool.map(lambda s, a: report(s, Words(locale), a), steps, accepts))
    return list(zip(steps, reports, strict=True))


@dataclass
class InputQuality:
    """One input of a dashboard: its quality now, and before its fix steps (if any)."""

    input: str  # as the dashboard names it
    after: QualityReport
    before: QualityReport | None  # the step the fix steps fix
    fixes: list[str]  # the fix steps, in order
    profiles: dict[str, Profiled] = field(default_factory=dict, repr=False)  # by step name


def fix_chain(plan: Plan, step: str) -> tuple[str, list[str]]:
    """The step that ``step``'s fix steps fix, and those fix steps in order (none: itself)."""
    config = plan.checked.steps.get(step)
    root = getattr(config, "fixes", None)
    if root is None:
        return step, []
    chain, name = [], step
    while name != root and name in plan.checked.steps:
        chain.append(name)
        refs = step_inputs(plan.checked.steps[name])
        if not refs:
            break
        name = split_ref(refs[0])[0]
    return root, [n for n in reversed(chain) if getattr(plan.checked.steps[n], "fixes", None)]


def dashboard_quality(
    plan: Plan,
    dashboard: str,
    target: ExecutionTarget,
    *,
    timeout_s: float,
    today: dt.date | None = None,
) -> list[InputQuality]:
    """The quality of a dashboard's inputs (in the dashboard's locale), and of the steps they
    fix when an input is the end of a chain of fix steps (the "before")."""
    step_plan = plan.steps[dashboard]
    config = plan.checked.steps[dashboard]
    locale = getattr(config, "locale", "nl-NL")
    names = list(config.inputs)
    refs = [f"{s}.{p}" for s, p in step_plan.inputs]
    kw = {"timeout_s": timeout_s, "locale": locale, "today": today}
    after = run_quality(plan, refs, target, **kw)
    chains = [fix_chain(plan, split_ref(name)[0]) for name in names]
    roots = [root for root, fixes in chains if fixes]
    before = dict(zip(roots, run_quality(plan, roots, target, **kw), strict=True)) if roots else {}
    result = []
    for name, (profile, report), (root, fixes) in zip(names, after, chains, strict=True):
        earlier = before.get(root) if fixes else None
        profiles = {report.step: profile}
        if earlier is not None:
            profiles[root] = earlier[0]
        result.append(InputQuality(name, report, earlier[1] if earlier else None, fixes, profiles))
    return result


def affected_rows(
    profile: Profiled, issues: list[Issue], max_rows: int
) -> tuple[list[Column], list[tuple[Any, ...]], int]:
    """The rows with any of these issues (at most ``max_rows``, in id order) and how many
    there are in all."""
    step = profile.step
    columns = [quoted(c.name) for c in step.columns]
    total = exp.alias_(exp.Window(this=exp.Count(this=exp.Star())), "_total")
    condition = exp.or_(*(i.predicate.copy() for i in issues)) if issues else exp.false()
    first_id = next((c.name for c in step.columns if is_id(c.name)), None)
    order = [exp.Ordered(this=quoted(first_id))] if first_id else None
    query = step.select(
        [*columns, total],
        helpers=profile.helpers + profile.link_columns(),
        joins=profile.joins(),
        where=condition,
        order=order,
        limit=max_rows,
    )
    rows = step.run(query, max_rows)
    count = rows[0][-1] if rows else 0
    return step.columns, [r[:-1] for r in rows], count


def acceptances(plan: Plan, step: str) -> dict[str, Any]:
    """The issues accepted as expected for ``step`` (issue id → its ``quality.accept`` entry).
    For the end of a chain of fix steps these are the ones of the step they fix and of every
    fix step in between, so adding or removing a fix step keeps them."""
    root, fixes = fix_chain(plan, step)
    found: dict[str, Any] = {}
    for name in dict.fromkeys([root, *fixes, step]):
        settings = getattr(plan.checked.steps.get(name), "quality", None)
        found.update({a.issue: a for a in settings.accept} if settings else {})
    return found


def accepted_in(plan: Plan, step: str) -> frozenset[str]:
    return frozenset(acceptances(plan, step))


def report(step: Profiled, words: Words, accepted: frozenset[str]) -> QualityReport:
    checks, issues = [], []
    for candidate in step.candidates:
        affected = candidate.known or 0
        dimension = KINDS[candidate.kind][0]
        status, note = ("issue", "") if affected else ("passed", "")
        if candidate.kind == "far_out" and affected > RARE * candidate.details["values"]:
            status = "not_reported"
            note = (
                f"{words.rows(affected)} are outside the range, more than 1% of the values: "
                "that is the column's normal spread."
            )
        checks.append(
            CheckResult(
                candidate.id, candidate.kind, dimension, candidate.columns, affected, status, note
            )
        )
        if status == "issue":
            issues.append(describe(candidate, step, words))
    issues.sort(key=lambda i: (-i.impact, i.id))
    counted = [i for i in issues if i.id not in accepted]
    grid = cells(step, checks, counted, [i for i in issues if i.id in accepted])
    overall, dimensions = score(counted, grid, step.rows)
    check_ids = {c.id for c in checks}
    return QualityReport(
        step.step.name,
        step.step.source,
        step.rows,
        overall,
        band(overall),
        dimensions,
        issues,
        checks,
        grid,
        sorted(accepted & {i.id for i in issues}),
        sorted(accepted - check_ids),
    )


def cells(
    step: Profiled, checks: list[CheckResult], issues: list[Issue], accepted: list[Issue]
) -> list[Cell]:
    """The heat map: per column and dimension the rows with a problem of that dimension
    (accepted issues left out, but marked)."""
    names = [c.name for c in step.step.columns]
    if any(c.columns == [ALL_COLUMNS] for c in checks):
        names.append(ALL_COLUMNS)
    grid = {(n, d): Cell(n, d, False) for n in names for d in DIMENSIONS}
    for check in checks:
        for column in check.columns:
            grid[(column, check.dimension)].checked = True
    for issue in accepted:
        for column in issue.columns:
            grid[(column, issue.dimension)].accepted = True
    many: list[tuple[Cell, list[Issue]]] = []
    for cell in grid.values():
        mine = [i for i in issues if i.dimension == cell.dimension and cell.column in i.columns]
        if not mine:
            continue
        cell.severity = max((i.severity for i in mine), key=lambda s: WEIGHT[s])
        if len(mine) == 1:
            cell.affected = mine[0].affected
        else:
            many.append((cell, mine))
    if many:  # one more query for the cells with several problems: rows with any of them
        projections = [count_if(exp.or_(*(i.predicate.copy() for i in mine))) for _, mine in many]
        query = step.step.select(
            projections, helpers=step.helpers + step.link_columns(), joins=step.joins()
        )
        (row,) = step.step.run(query)
        for (cell, _), affected in zip(many, row, strict=True):
            cell.affected = affected or 0
    return list(grid.values())
