"""Workflow file format v1: models, YAML load/save and file locations.

See docs/workflow-format.md. A workflow is parsed in two stages:

1. ``Workflow`` checks the top level (name, version, connection, layout) and keeps each step's
   config as a plain dict, so a file with one broken step can still be loaded, shown and saved.
2. ``parse_step`` turns one step config into a typed step model, or returns its issues.
   ``app.engine.graph.check_workflow`` does this for all steps and checks the references.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

FORMAT_VERSION = 1
WORKFLOW_NAME = r"^[a-z0-9]+(-[a-z0-9]+)*$"
STEP_NAME = r"^[a-z][a-z0-9_]*$"
_STEP_NAME_RE = re.compile(STEP_NAME)
_WORKFLOW_NAME_RE = re.compile(WORKFLOW_NAME)
MAX_NAME_LENGTH = 64

# Output ports per tool; the first one is the default.
TOOL_PORTS: dict[str, tuple[str, ...]] = {
    "input": ("out",),
    "select": ("out",),
    "filter": ("true", "false"),
    "formula": ("out",),
    "join": ("inner", "left_unmatched", "right_unmatched"),
    "union": ("out",),
    "summarize": ("out",),
    "sort": ("out",),
    "unique": ("unique", "duplicates"),
    "dashboard": (),  # an end point: nothing reads from a dashboard
}
CAST_TYPES = ("string", "integer", "decimal", "double", "boolean", "date", "timestamp")
AGGREGATES = ("sum", "avg", "min", "max", "count", "count_distinct")

CastType = Literal["string", "integer", "decimal", "double", "boolean", "date", "timestamp"]
Aggregate = Literal["sum", "avg", "min", "max", "count", "count_distinct"]
ColumnName = Annotated[str, Field(min_length=1)]
Ref = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)?$")]


@dataclass(frozen=True)
class Issue:
    """A problem found in a workflow. ``step`` is None for workflow-level issues."""

    step: str | None
    message: str
    field: str | None = None


class WorkflowFormatError(ValueError):
    """The file is not valid YAML or not a valid workflow at the top level."""

    def __init__(self, issues: list[Issue]) -> None:
        super().__init__("; ".join(i.message for i in issues))
        self.issues = issues


# ---------------------------------------------------------------- top level


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=WORKFLOW_NAME, max_length=MAX_NAME_LENGTH)
    version: Literal[1]
    connection: str = Field(min_length=1)
    description: str | None = None
    steps: dict[str, dict[str, Any]] = Field(default_factory=dict)
    layout: dict[str, tuple[float, float]] = Field(default_factory=dict)

    @field_validator("steps")
    @classmethod
    def _step_names(cls, steps: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        for name in steps:
            if not _STEP_NAME_RE.match(name) or len(name) > MAX_NAME_LENGTH:
                raise ValueError(
                    f"step name {name!r} must start with a lowercase letter and contain only "
                    "lowercase letters, digits and underscores"
                )
        return steps


# ---------------------------------------------------------------- steps


class _Step(BaseModel):
    model_config = ConfigDict(extra="forbid")


ISSUE_ID = r"^[a-z_]+:[^\s].*$"  # check kind and column(s), e.g. "empty:fax"


class QualityAccept(_Step):
    """A data-quality issue accepted as expected: shown, but not counted in the score."""

    issue: str = Field(pattern=ISSUE_ID)
    reason: str = Field(min_length=1)
    by: str | None = None
    date: str | None = None  # ISO date, quoted in YAML (an unquoted date is rejected)

    @field_validator("date")
    @classmethod
    def _iso_date(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                dt.date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("must be a date written as YYYY-MM-DD") from exc
        return value


class QualitySettings(_Step):
    accept: list[QualityAccept] = Field(default_factory=list)

    @field_validator("accept")
    @classmethod
    def _once(cls, value: list[QualityAccept]) -> list[QualityAccept]:
        issues = [a.issue for a in value]
        if len(set(issues)) != len(issues):
            raise ValueError("the same issue is accepted twice")
        return value


class _ToolStep(_Step):
    """Fields every step may have."""

    fixes: str | None = Field(None, pattern=STEP_NAME)  # the step whose data this step fixes
    quality: QualitySettings | None = None


class InputStep(_ToolStep):
    tool: Literal["input"]
    table: str = Field(min_length=1)


class SelectStep(_ToolStep):
    tool: Literal["select"]
    input: Ref
    keep: list[ColumnName] | None = None
    drop: list[ColumnName] | None = None
    rename: dict[str, ColumnName] = Field(default_factory=dict)
    cast: dict[str, CastType] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _keep_or_drop(self) -> SelectStep:
        if self.keep is not None and self.drop is not None:
            raise ValueError("use either 'keep' or 'drop', not both")
        return self


class FilterStep(_ToolStep):
    tool: Literal["filter"]
    input: Ref
    where: str = Field(min_length=1)


class FormulaStep(_ToolStep):
    tool: Literal["formula"]
    input: Ref
    set: dict[str, str] = Field(min_length=1)

    @field_validator("set")
    @classmethod
    def _non_empty(cls, assignments: dict[str, str]) -> dict[str, str]:
        for column, expression in assignments.items():
            if not column or not expression.strip():
                raise ValueError("every assignment needs a column name and an expression")
        return assignments


class JoinKey(_Step):
    left: ColumnName
    right: ColumnName


class JoinStep(_ToolStep):
    tool: Literal["join"]
    left: Ref
    right: Ref
    keys: list[ColumnName | JoinKey] = Field(min_length=1)


class UnionStep(_ToolStep):
    tool: Literal["union"]
    inputs: list[Ref] = Field(min_length=2)
    mode: Literal["by_name", "by_position"] = "by_name"


class SummarizeStep(_ToolStep):
    tool: Literal["summarize"]
    input: Ref
    group_by: list[ColumnName] = Field(default_factory=list)
    measures: dict[str, dict[Aggregate, ColumnName]] = Field(default_factory=dict)

    @field_validator("measures")
    @classmethod
    def _one_function_each(cls, measures: dict[str, dict[str, str]]) -> dict[str, dict[str, str]]:
        for output, spec in measures.items():
            if not output:
                raise ValueError("every measure needs an output name")
            if len(spec) != 1:
                raise ValueError(
                    f"measure {output!r} needs exactly one function, e.g. {{sum: revenue}}"
                )
        return measures

    @model_validator(mode="after")
    def _something_to_do(self) -> SummarizeStep:
        if not self.group_by and not self.measures:
            raise ValueError("set 'group_by', 'measures' or both")
        return self


class SortStep(_ToolStep):
    tool: Literal["sort"]
    input: Ref
    by: dict[str, Literal["asc", "desc"]] = Field(min_length=1)


class UniqueStep(_ToolStep):
    tool: Literal["unique"]
    input: Ref
    keys: list[ColumnName] = Field(min_length=1)  # one row per combination of these
    keep: Literal["first", "last"] = "first"
    order_by: dict[str, Literal["asc", "desc"]] = Field(default_factory=dict)  # default: all


class _Measure(_Step):
    """A widget's measure: ``{function: column}``, e.g. ``{sum: revenue}`` (as in Summarize)."""

    measure: dict[Aggregate, ColumnName]
    source: Ref | None = None  # one of the dashboard's inputs; default: the first
    format: Literal["number", "currency", "percent"] = "number"  # currency = euro

    @field_validator("measure")
    @classmethod
    def _one_function(cls, measure: dict[str, str]) -> dict[str, str]:
        if len(measure) != 1:
            raise ValueError("needs exactly one function, e.g. {sum: revenue}")
        return measure


class DashboardKpi(_Measure):
    label: str | None = None


class DashboardChart(_Measure):
    label: str | None = None
    type: Literal["auto", "bar", "line"] = "auto"  # auto: line over dates, bars otherwise
    x: ColumnName


class DashboardDate(_Step):
    column: ColumnName
    period: Literal["month", "quarter", "year"] = "month"


class DashboardTable(_Step):
    source: Ref | None = None
    columns: list[ColumnName] | None = None  # default: all columns


class DashboardStep(_ToolStep):
    tool: Literal["dashboard"]
    inputs: list[Ref] = Field(min_length=1)
    title: str | None = None
    locale: Literal["nl-NL", "en-GB", "en-US", "de-DE"] = "nl-NL"  # number format
    date: DashboardDate | None = None
    filters: list[ColumnName] = Field(default_factory=list)
    kpis: list[DashboardKpi] = Field(default_factory=list)
    charts: list[DashboardChart] = Field(default_factory=list)
    table: DashboardTable | None = None

    @model_validator(mode="after")
    def _sources_are_inputs(self) -> DashboardStep:
        if len(set(self.inputs)) != len(self.inputs):
            raise ValueError("'inputs' lists the same step twice")
        widgets: list[tuple[str, _Measure | DashboardTable | None]] = [
            *((f"kpis.{i}", k) for i, k in enumerate(self.kpis)),
            *((f"charts.{i}", c) for i, c in enumerate(self.charts)),
            ("table", self.table),
        ]
        for where, widget in widgets:
            source = widget.source if widget is not None else None
            if source is not None and source not in self.inputs:
                raise ValueError(f"'{where}.source' must be one of the inputs")
        return self


Step = Annotated[
    InputStep | SelectStep | FilterStep | FormulaStep | JoinStep | UnionStep | SummarizeStep
    | SortStep | UniqueStep | DashboardStep,
    Field(discriminator="tool"),
]  # fmt: skip
_STEP_ADAPTER: TypeAdapter[Step] = TypeAdapter(Step)


def step_inputs(step: Step) -> list[str]:
    """The references (``step`` or ``step.port``) a step reads from, in order."""
    if isinstance(step, InputStep):
        return []
    if isinstance(step, JoinStep):
        return [step.left, step.right]
    if isinstance(step, UnionStep | DashboardStep):
        return list(step.inputs)
    return [step.input]


def split_ref(ref: str) -> tuple[str, str | None]:
    """``"joined.left_unmatched"`` → ``("joined", "left_unmatched")``; no port → None."""
    step, _, port = ref.partition(".")
    return step, port or None


def parse_step(name: str, config: dict[str, Any]) -> tuple[Step | None, list[Issue]]:
    """Validate one step config. Returns the typed step, or None and its issues."""
    tool = config.get("tool")
    if tool is None:
        return None, [Issue(name, "'tool' is required", "tool")]
    if tool not in TOOL_PORTS:
        available = ", ".join(TOOL_PORTS)
        return None, [Issue(name, f"unknown tool {tool!r} (available: {available})", "tool")]
    try:
        return _STEP_ADAPTER.validate_python(config), []
    except ValidationError as exc:
        return None, _issues_from(exc, step=name, skip=1)


def _issues_from(exc: ValidationError, step: str | None, skip: int) -> list[Issue]:
    """Turn pydantic errors into readable issues. ``skip`` drops leading location parts
    (the discriminator tag for steps)."""
    issues = []
    for error in exc.errors():
        loc = [str(part) for part in error["loc"][skip:] if part != "[key]"]
        field = ".".join(loc) or None
        kind = error["type"]
        if kind == "missing":
            message = f"'{field}' is required"
        elif kind == "extra_forbidden":
            message = f"unknown field '{field}'"
        else:
            message = error["msg"].removeprefix("Value error, ")
            if field:
                message = f"'{field}': {message}"
        issues.append(Issue(step, message, field))
    return issues


# ---------------------------------------------------------------- YAML


# YAML 1.1 parsers (like PyYAML) and YAML 1.2 parsers disagree on some plain (unquoted)
# values: `no` is a boolean in 1.1 but text in 1.2, `1e3` is text in PyYAML but a number in
# 1.2. Flowbench therefore always quotes such values when writing, and refuses them unquoted
# when reading wherever the schema expects text. Then every parser reads our files the same.

_BOOLEAN_WORDS = {"y", "yes", "n", "no", "true", "false", "on", "off"}
_NULL_WORDS = {"", "~", "null"}
_NUMBER_RE = re.compile(
    r"""[-+]?(
        [0-9][0-9_]*(\.[0-9_]*)?([eE][-+]?[0-9]+)?      # 12, 1_000, 1.5, 1e3
      | \.[0-9][0-9_]*([eE][-+]?[0-9]+)?               # .5
      | 0x[0-9a-fA-F_]+ | 0o[0-7_]+ | 0b[01_]+         # hex, octal, binary
      | [0-9][0-9_]*(:[0-5]?[0-9])+(\.[0-9_]*)?        # 12:30 (base 60 in YAML 1.1)
      | \.(inf|Inf|INF)
    )|\.(nan|NaN|NAN)""",
    re.VERBOSE,
)
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}([Tt\s].*)?")
_SPECIAL_FIRST = set("-?:,[]{}#&*!|>'\"%@`")


def ambiguous_kind(text: str) -> str | None:
    """What a YAML parser might read this unquoted text as, other than text:
    "boolean", "null", "number" or "date". None if it is always read as text."""
    lowered = text.lower()
    if lowered in _BOOLEAN_WORDS:
        return "boolean"
    if lowered in _NULL_WORDS:
        return "null"
    if _NUMBER_RE.fullmatch(text):
        return "number"
    if _DATE_RE.fullmatch(text):
        return "date"
    return None


def _needs_quotes(text: str) -> bool:
    return ambiguous_kind(text) is not None or text[0] in _SPECIAL_FIRST or text != text.strip()


class StrictSafeLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate keys instead of silently keeping the last one."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        seen: set[Any] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise yaml.constructor.ConstructorError(
                    None, None, f"duplicate key {key!r}", key_node.start_mark
                )
            seen.add(key)
        return super().construct_mapping(node, deep=deep)


class _FlowDict(dict):  # type: ignore[type-arg]
    """Marks a mapping that should be written on one line (``{tool: input, ...}``)."""


class _FlowList(list):  # type: ignore[type-arg]
    """Marks a list that should be written on one line (``[40, 60]``)."""


class _Dumper(yaml.SafeDumper):
    def ignore_aliases(self, data: Any) -> bool:
        return True  # never write anchors (&id001) or aliases (*id001); repeat the value


def _represent_str(dumper: yaml.SafeDumper, text: str) -> yaml.ScalarNode:
    style = '"' if _needs_quotes(text) else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


_Dumper.add_representer(str, _represent_str)
_Dumper.add_representer(
    _FlowDict, lambda d, data: d.represent_mapping("tag:yaml.org,2002:map", data, True)
)
_Dumper.add_representer(
    _FlowList, lambda d, data: d.represent_sequence("tag:yaml.org,2002:seq", data, True)
)

_STR_TAG = "tag:yaml.org,2002:str"
_KIND_BY_TAG = {
    "tag:yaml.org,2002:bool": "boolean",
    "tag:yaml.org,2002:int": "number",
    "tag:yaml.org,2002:float": "number",
    "tag:yaml.org,2002:null": "null",
    "tag:yaml.org,2002:timestamp": "date",
}


def _value_allowed(path: tuple[str, ...], kind: str | None) -> bool:
    """Positions where the schema expects something other than text."""
    if path == ("version",):
        return kind == "number"
    if len(path) == 3 and path[0] == "layout":
        return kind == "number"
    if path == ("description",):
        return kind == "null"
    return False


def _check_plain_scalars(
    node: yaml.Node, path: tuple[str, ...], issues: list[Issue], seen: set[int] | None = None
) -> None:
    """Report unquoted keys and values that are, or may be, read as something other than
    text where the workflow schema expects text. Also rejects anchors/aliases (a node that
    appears twice), which workflow files don't need and which could make this walk loop
    forever or blow up."""
    seen = set() if seen is None else seen
    if isinstance(node, yaml.MappingNode | yaml.SequenceNode):
        if id(node) in seen:
            issues.append(_issue_at(path, "anchors and aliases (& and *) are not supported"))
            return
        seen.add(id(node))
    if isinstance(node, yaml.MappingNode):
        for key_node, value_node in node.value:
            key_text = str(key_node.value)
            _check_scalar(key_node, path, issues, is_key=True)
            _check_plain_scalars(value_node, (*path, key_text), issues, seen)
    elif isinstance(node, yaml.SequenceNode):
        for i, item in enumerate(node.value):
            _check_plain_scalars(item, (*path, str(i)), issues, seen)
    elif isinstance(node, yaml.ScalarNode):
        _check_scalar(node, path, issues, is_key=False)


def _check_scalar(
    node: yaml.Node, path: tuple[str, ...], issues: list[Issue], *, is_key: bool
) -> None:
    if not isinstance(node, yaml.ScalarNode) or node.style is not None:
        return  # quoted, or not a scalar
    text = node.value
    read_as = _KIND_BY_TAG.get(node.tag) if node.tag != _STR_TAG else None
    kind = read_as or ambiguous_kind(text)
    if kind is None or (not is_key and _value_allowed(path, read_as)):
        return
    if kind == "null" and text == "" and not is_key:
        issues.append(_issue_at(path, f"'{_dotted(path)}' has no value"))
        return
    verb = "was read as" if read_as else "can be read as"
    if is_key and path in (("steps",), ("layout",)):
        what = "step name"
    elif is_key:
        what = f"key in '{_dotted(path)}'" if path else "key"
    else:
        what = f"'{_dotted(path)}' value"
    message = f'{what} `{text}` {verb} a {kind}; write it as "{text}"'
    issues.append(_issue_at(path if not is_key else (*path, text), message))


def _dotted(path: tuple[str, ...]) -> str:
    return ".".join(path)


def _issue_at(path: tuple[str, ...], message: str) -> Issue:
    if len(path) >= 2 and path[0] == "steps":
        return Issue(path[1], message, ".".join(path[2:]) or None)
    return Issue(None, message, _dotted(path) or None)


def load_workflow_text(text: str) -> Workflow:
    """Parse YAML text into a Workflow. Raises WorkflowFormatError."""
    loader = StrictSafeLoader(text)  # SafeLoader subclass only (D13)
    try:
        node = loader.get_single_node()
        issues: list[Issue] = []
        if node is not None:
            _check_plain_scalars(node, (), issues)
        if issues:
            raise WorkflowFormatError(issues)
        data = loader.construct_document(node) if node is not None else None
    except yaml.YAMLError as exc:
        raise WorkflowFormatError([Issue(None, f"invalid YAML: {exc}")]) from exc
    finally:
        loader.dispose()
    return workflow_from_data(data)


def workflow_from_data(data: Any) -> Workflow:
    """Validate already-parsed data (from YAML or JSON). Raises WorkflowFormatError."""
    if not isinstance(data, dict):
        raise WorkflowFormatError([Issue(None, "a workflow must be a mapping of fields")])
    try:
        return Workflow.model_validate(data)
    except ValidationError as exc:
        raise WorkflowFormatError(_issues_from(exc, step=None, skip=0)) from exc


def dump_workflow(workflow: Workflow) -> str:
    """Write a workflow as readable YAML: one line per step, fields in a fixed order."""
    data: dict[str, Any] = {
        "name": workflow.name,
        "version": workflow.version,
        "connection": workflow.connection,
    }
    if workflow.description:
        data["description"] = workflow.description
    data["steps"] = {name: _step_yaml(cfg) for name, cfg in workflow.steps.items()}
    if workflow.layout:
        data["layout"] = {
            name: _FlowList(_tidy_number(v) for v in xy) for name, xy in workflow.layout.items()
        }
    return yaml.dump(data, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=1_000_000)


def _step_yaml(config: dict[str, Any]) -> dict[str, Any]:
    """One line per step; a dashboard (a long config) or a step with quality settings gets one
    line per field, widget and accepted issue."""
    if config.get("tool") != "dashboard" and "quality" not in config:
        return _FlowDict(_tool_first(config))
    block: dict[str, Any] = {}
    for key, value in _tool_first(config).items():
        if key == "quality" and isinstance(value, dict):
            block[key] = {
                k: [_FlowDict(a) if isinstance(a, dict) else a for a in v]
                if isinstance(v, list) else v
                for k, v in value.items()
            }  # fmt: skip
        elif isinstance(value, list) and any(isinstance(v, dict) for v in value):
            block[key] = [_FlowDict(v) if isinstance(v, dict) else v for v in value]
        elif isinstance(value, dict):
            block[key] = _FlowDict(value)
        elif isinstance(value, list):
            block[key] = _FlowList(value)
        else:
            block[key] = value
    return block


def _tool_first(config: dict[str, Any]) -> dict[str, Any]:
    if "tool" not in config:
        return dict(config)
    return {"tool": config["tool"], **{k: v for k, v in config.items() if k != "tool"}}


def _tidy_number(value: float) -> float | int:
    return int(value) if float(value).is_integer() else value


# ---------------------------------------------------------------- files


def workflow_path(folder: Path, name: str) -> Path:
    """The file for workflow ``name`` inside ``folder``. Rejects names that are not valid
    workflow names (so a name can never point outside the folder)."""
    if not _WORKFLOW_NAME_RE.match(name) or len(name) > MAX_NAME_LENGTH:
        raise WorkflowFormatError([Issue(None, f"invalid workflow name {name!r}")])
    path = (folder / f"{name}.yaml").resolve()
    if path.parent != folder.resolve():
        raise WorkflowFormatError([Issue(None, f"invalid workflow name {name!r}")])
    return path


def load_workflow_file(folder: Path, name: str) -> Workflow:
    path = workflow_path(folder, name)
    workflow = load_workflow_text(path.read_text(encoding="utf-8"))
    if workflow.name != name:
        raise WorkflowFormatError(
            [Issue(None, f"file {path.name} contains workflow {workflow.name!r}")]
        )
    return workflow


def save_workflow_file(folder: Path, workflow: Workflow) -> Path:
    path = workflow_path(folder, workflow.name)
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(dump_workflow(workflow), encoding="utf-8", newline="\n")
    return path
