"""Select: keep or drop columns, rename them and change their type."""

from __future__ import annotations

from sqlglot import exp

from app.engine.columns import CAST_SQL_TYPES, ColumnError, check_unique, quoted, resolve
from app.engine.tools.base import (
    CompiledPort,
    PlanContext,
    Planned,
    ToolError,
    WarningCheck,
    wrap,
)
from app.engine.workflow import SelectStep
from app.targets.base import Column


def plan(step: SelectStep, inputs: list[list[Column]], ctx: PlanContext) -> Planned:
    columns = inputs[0]
    if step.keep is not None:
        kept = [_find(name, columns, "keep") for name in step.keep]
        _no_repeats([c.name for c in kept], "keep")
    else:
        dropped = {_find(name, columns, "drop").name for name in step.drop or []}
        kept = [c for c in columns if c.name not in dropped]
    kept_names = [c.name for c in kept]

    renames = {_kept(name, columns, kept_names, "rename", "renamed"): new
               for name, new in step.rename.items()}  # fmt: skip
    casts = {_kept(name, columns, kept_names, "cast", "cast"): typ
             for name, typ in step.cast.items()}  # fmt: skip

    fields = []  # (source name, output name, cast type or None)
    outputs = []
    for column in kept:
        out_name = renames.get(column.name, column.name)
        cast = casts.get(column.name)
        fields.append((column.name, out_name, cast))
        outputs.append(Column(out_name, cast or column.type))
    try:
        check_unique(c.name for c in outputs)
    except ColumnError as exc:
        raise wrap(exc, "rename") from exc
    if not outputs:
        raise ToolError("no columns left: keep at least one", "drop")
    return Planned({"out": outputs}, {"fields": fields})


def compile(step: SelectStep, planned: Planned, sources: list) -> dict[str, CompiledPort]:
    projections = []
    for source_name, out_name, cast in planned.state["fields"]:
        value: exp.Expression = quoted(source_name)
        if cast:
            value = exp.TryCast(this=value, to=exp.DataType.build(CAST_SQL_TYPES[cast]))
        if cast or out_name != source_name:
            value = exp.alias_(value, out_name, quoted=True)
        projections.append(value)
    return {"out": CompiledPort(exp.select(*projections).from_(sources[0].copy()))}


def warning_checks(step: SelectStep, planned: Planned) -> list[WarningCheck]:
    """Values that were non-empty before a cast and empty after it."""
    checks = []
    for source_name, _out, cast in planned.state["fields"]:
        if cast:
            col = quoted(source_name)
            converted = exp.TryCast(this=col.copy(), to=exp.DataType.build(CAST_SQL_TYPES[cast]))
            lost = exp.Sub(this=exp.Count(this=col), expression=exp.Count(this=converted))
            message = (
                f"{{n}} in `{source_name}` couldn't be converted to {cast} and {{verb}} now empty"
            )
            checks.append(WarningCheck(lost, message))
    return checks


def _find(name: str, columns: list[Column], field: str) -> Column:
    try:
        return resolve(name, columns)
    except ColumnError as exc:
        raise wrap(exc, field) from exc


def _kept(name: str, columns: list[Column], kept: list[str], field: str, verb: str) -> str:
    found = _find(name, columns, field).name
    if found not in kept:
        raise ToolError(f"column '{found}' is dropped, so it can't be {verb}", field)
    return found


def _no_repeats(names: list[str], field: str) -> None:
    seen = set()
    for name in names:
        if name in seen:
            raise ToolError(f"column '{name}' is listed twice", field)
        seen.add(name)
