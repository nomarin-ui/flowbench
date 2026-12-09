"""Validate the SQL expressions used by Filter (``where``) and Formula (``set``).

An expression must be exactly **one SQL expression** (D3): no statements, no SELECT or
subqueries, no semicolons, no comments, no aggregates or window functions, and only functions
from an allowlist (D22). Every column it uses must exist; column names are matched without
regard to case (as DuckDB and Databricks do) and rewritten to their exact, quoted names.

Expressions are always read as DuckDB-flavoured SQL, whatever the target, so a workflow stays
portable; the compiler writes them out in the target's dialect.
"""

from __future__ import annotations

import difflib
from collections.abc import Sequence
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.tokens import TokenType

EXPRESSION_DIALECT = "duckdb"
MAX_EXPRESSION_LENGTH = 5000

# Functions an expression may call, by SQLGlot node type. Extend on request (D22).
ALLOWED_FUNCTIONS: dict[str, tuple[type[exp.Expression], ...]] = {
    "text": (
        exp.Upper, exp.Lower, exp.Trim, exp.Length, exp.Substring, exp.Replace, exp.Concat,
        exp.ConcatWs, exp.Left, exp.Right, exp.StrPosition, exp.StartsWith, exp.Contains,
        exp.Pad, exp.SplitPart, exp.RegexpLike, exp.RegexpReplace,
    ),
    "number": (
        exp.Abs, exp.Round, exp.Ceil, exp.Floor, exp.Sqrt, exp.Pow, exp.Ln, exp.Log, exp.Exp,
        exp.Sign, exp.Greatest, exp.Least,
    ),
    "null": (exp.Coalesce, exp.Nullif),
    "date": (
        exp.CurrentDate, exp.CurrentTimestamp, exp.TimestampTrunc, exp.DateTrunc, exp.DateDiff,
        exp.Extract, exp.Year, exp.Month, exp.Day, exp.Quarter, exp.Week, exp.DayOfWeek,
        exp.TimeToStr, exp.DateFromParts,
    ),
    "condition and type": (exp.If, exp.Case, exp.Cast, exp.TryCast),
}  # fmt: skip

# Building blocks that are not function calls: columns, literals and operators.
_ALLOWED_NODES: tuple[type[exp.Expression], ...] = (
    exp.Column, exp.Identifier, exp.Literal, exp.Boolean, exp.Null, exp.Paren, exp.Var,
    exp.DataType, exp.DataTypeParam, exp.Interval,
    exp.Neg, exp.Not, exp.And, exp.Or,
    exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE, exp.Is, exp.NullSafeEQ, exp.NullSafeNEQ,
    exp.Like, exp.ILike, exp.In, exp.Between,
    exp.Add, exp.Sub, exp.Mul, exp.Div, exp.IntDiv, exp.Mod, exp.DPipe,
)  # fmt: skip
_ALLOWED = _ALLOWED_NODES + tuple(f for group in ALLOWED_FUNCTIONS.values() for f in group)


class ExpressionError(ValueError):
    """The expression is not a single, allowed SQL expression over known columns."""


@dataclass(frozen=True)
class ParsedExpression:
    tree: exp.Expression  # columns rewritten to their exact names, quoted
    columns: list[str]  # columns used, exact names, in order of first use


def allowed_function_names() -> list[str]:
    """SQL names of the allowed functions, for help texts and error messages."""
    return sorted({f.sql_names()[0] if f.sql_names() else f.__name__.upper()
                   for group in ALLOWED_FUNCTIONS.values() for f in group})  # fmt: skip


def parse_expression(text: str, columns: Sequence[str]) -> ParsedExpression:
    """Check ``text`` against the rules above, with ``columns`` as the available columns."""
    if not text.strip():
        raise ExpressionError("the expression is empty")
    if len(text) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(f"the expression is longer than {MAX_EXPRESSION_LENGTH} characters")

    try:
        tokens = sqlglot.tokenize(text, read=EXPRESSION_DIALECT)
    except TokenError as exc:
        raise ExpressionError(f"could not read the expression: {exc}") from exc
    if any(t.token_type == TokenType.SEMICOLON for t in tokens):
        raise ExpressionError("';' is not allowed: write a single expression")
    if any(t.comments for t in tokens):
        raise ExpressionError("comments (-- or /* */) are not allowed in an expression")

    try:
        statements = sqlglot.parse(text, read=EXPRESSION_DIALECT)
    except ParseError as exc:
        raise ExpressionError(f"could not read the expression: {_first_line(exc)}") from exc
    if len(statements) != 1 or statements[0] is None:
        raise ExpressionError("write exactly one expression")
    tree = statements[0]

    for node in tree.walk():
        if not isinstance(node, _ALLOWED):
            raise ExpressionError(_not_allowed(node, is_root=node is tree))

    used: list[str] = []
    for column in list(tree.find_all(exp.Column)):
        if column.table:
            raise ExpressionError(
                f"'{column.sql(EXPRESSION_DIALECT)}': table prefixes are not allowed, "
                "use the column name only"
            )
        name = _resolve(column.name, columns)
        if name not in used:
            used.append(name)
        column.replace(exp.column(name, quoted=True))
    return ParsedExpression(tree, used)


def _resolve(name: str, columns: Sequence[str]) -> str:
    if name in columns:
        return name
    matches = [c for c in columns if c.lower() == name.lower()]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        options = ", ".join(f'"{m}"' for m in matches)
        raise ExpressionError(f"column '{name}' is ambiguous: write one of {options} exactly")
    message = f"unknown column '{name}'"
    close = difflib.get_close_matches(name.lower(), [c.lower() for c in columns], n=1)
    if close:
        suggestion = next(c for c in columns if c.lower() == close[0])
        message += f" (did you mean '{suggestion}'?)"
    raise ExpressionError(message)


def _not_allowed(node: exp.Expression, *, is_root: bool) -> str:
    if isinstance(node, exp.Query | exp.Subquery | exp.Exists):
        return "SELECT queries and subqueries are not allowed: write a single expression"
    if isinstance(node, exp.AggFunc):
        return f"aggregate function {_func_name(node)} is not allowed here: use a Summarize step"
    if isinstance(node, exp.Window):
        return "window functions (… OVER …) are not supported"
    if isinstance(node, exp.Alias):
        return "aliases (AS name) are not allowed: the step sets the column name"
    if isinstance(node, exp.Array) and is_root:
        return (
            "square brackets are not supported yet: write the column name, in double quotes "
            'if it has spaces or capitals (e.g. "Order Date")'
        )
    if isinstance(node, exp.Placeholder | exp.Parameter):
        return "parameters ($1, ?) are not allowed"
    if isinstance(node, exp.Star):
        return "* is not allowed in an expression"
    if isinstance(node, exp.Func):
        return f"function {_func_name(node)} is not available"
    if is_root and not isinstance(node, exp.Condition):
        # DROP, INSERT, SET, ATTACH, COPY, PRAGMA, … (SQLGlot has no common base class)
        return "statements (like DROP, INSERT or SET) are not allowed: write a single expression"
    snippet = node.sql(EXPRESSION_DIALECT)
    snippet = snippet if len(snippet) <= 40 else snippet[:37] + "..."
    return f"'{snippet}' is not allowed in an expression"


def _func_name(node: exp.Expression) -> str:
    if isinstance(node, exp.Anonymous):
        return str(node.name).upper()
    return node.sql_name() if isinstance(node, exp.Func) else type(node).__name__.upper()


def _first_line(exc: Exception) -> str:
    return str(exc).splitlines()[0] if str(exc) else type(exc).__name__
