"""Join: match rows of ``left`` and ``right`` on key columns.

Ports: ``inner`` (matched rows), ``left_unmatched`` and ``right_unmatched`` (rows of one side
without a match). Empty (NULL) keys never match. In ``inner``, a key with the same name on both
sides appears once; any other right-side column whose name is taken gets ``_right``, then
``_right_2``, ``_right_3``, … (D18).
"""

from __future__ import annotations

from sqlglot import exp

from app.engine.columns import ColumnError, resolve
from app.engine.tools.base import CompiledPort, PlanContext, Planned, ToolError, wrap
from app.engine.workflow import JoinKey, JoinStep
from app.targets.base import Column

_NUMBERS = {"integer", "decimal", "double"}
LEFT, RIGHT = "l", "r"


def plan(step: JoinStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    left, right = inputs
    pairs: list[tuple[Column, Column]] = []
    for key in step.keys:
        left_name, right_name = (key.left, key.right) if isinstance(key, JoinKey) else (key, key)
        pair = (_find(left_name, left, "left"), _find(right_name, right, "right"))
        if pair in pairs:
            raise ToolError(f"key '{pair[0].name}' is listed twice", "keys")
        _check_types(*pair)
        pairs.append(pair)

    shared_keys = {r.name for lc, r in pairs if lc.name.lower() == r.name.lower()}
    taken = {c.name.lower() for c in left} | {c.name.lower() for c in right}
    used = {c.name.lower() for c in left}
    right_fields: list[tuple[str, str]] = []  # (right column, output name)
    for column in right:
        if column.name in shared_keys:
            continue
        name = column.name
        if name.lower() in used:
            name, n = f"{column.name}_right", 2
            while name.lower() in taken or name.lower() in used:
                name, n = f"{column.name}_right_{n}", n + 1
        used.add(name.lower())
        right_fields.append((column.name, name))

    types = {c.name: c.type for c in right}
    inner = list(left) + [Column(out, types[src]) for src, out in right_fields]
    return Planned(
        {"inner": inner, "left_unmatched": list(left), "right_unmatched": list(right)},
        {"pairs": [(lc.name, r.name) for lc, r in pairs], "right_fields": right_fields},
    )


def compile(step: JoinStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    left_src, right_src = sources
    pairs = planned.state["pairs"]

    def on() -> exp.Expression:
        return exp.and_(*(exp.EQ(this=_col(lname, LEFT), expression=_col(rname, RIGHT))
                          for lname, rname in pairs))  # fmt: skip

    left_cols = [_col(c.name, LEFT) for c in planned.outputs["left_unmatched"]]
    right_cols = [
        exp.alias_(_col(src, RIGHT), out, quoted=True) if out != src else _col(src, RIGHT)
        for src, out in planned.state["right_fields"]
    ]
    inner = (
        exp.select(*left_cols, *right_cols)
        .from_(_aliased(left_src, LEFT))
        .join(_aliased(right_src, RIGHT), on=on(), join_type="inner")
    )

    def unmatched(keep_src: exp.Table, keep: str, other_src: exp.Table, other: str,
                  columns: list[Column]) -> exp.Select:  # fmt: skip
        match = exp.select("1").from_(_aliased(other_src, other)).where(on())
        return (
            exp.select(*(_col(c.name, keep) for c in columns))
            .from_(_aliased(keep_src, keep))
            .where(exp.not_(exp.Exists(this=match)))
        )

    return {
        "inner": CompiledPort(inner),
        "left_unmatched": CompiledPort(
            unmatched(left_src, LEFT, right_src, RIGHT, planned.outputs["left_unmatched"])
        ),
        "right_unmatched": CompiledPort(
            unmatched(right_src, RIGHT, left_src, LEFT, planned.outputs["right_unmatched"])
        ),
    }


def _find(name: str, columns: list[Column], side: str) -> Column:
    try:
        return resolve(name, columns)
    except ColumnError as exc:
        raise wrap(ColumnError(f"{side} side: {exc}"), "keys") from exc


def _check_types(left: Column, right: Column) -> None:
    a, b = left.type, right.type
    if "unknown" in (a, b) or a == b or (a in _NUMBERS and b in _NUMBERS):
        return
    raise ToolError(
        f"key '{left.name}' is {a} but '{right.name}' is {b}: make them the same type "
        "with a Select step first",
        "keys",
    )


def _col(name: str, table: str) -> exp.Column:
    return exp.column(name, table=table, quoted=True)


def _aliased(source: exp.Table, alias: str) -> exp.Table:
    table = source.copy()
    table.set("alias", exp.TableAlias(this=exp.to_identifier(alias)))
    return table
