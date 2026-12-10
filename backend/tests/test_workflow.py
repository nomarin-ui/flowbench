from pathlib import Path
from textwrap import dedent, indent

import pytest
import yaml

from app.engine.graph import check_workflow
from app.engine.workflow import (
    FilterStep,
    JoinKey,
    JoinStep,
    SummarizeStep,
    Workflow,
    WorkflowFormatError,
    dump_workflow,
    load_workflow_file,
    load_workflow_text,
    parse_step,
    save_workflow_file,
    split_ref,
    workflow_from_data,
    workflow_path,
)

EXAMPLE = dedent(
    """\
    name: revenue-by-region
    version: 1
    connection: local
    description: Revenue per region this year
    steps:
      lines: {tool: input, table: demo.sales.order_lines}
      orders: {tool: input, table: demo.sales.orders}
      customers: {tool: input, table: demo.sales.customers}
      with_order: {tool: join, left: lines, right: orders, keys: [order_id]}
      with_cust: {tool: join, left: with_order, right: customers, keys: [customer_id]}
      revenue: {tool: formula, input: with_cust, set: {revenue: quantity * unit_price * (1 - discount)}}
      this_year: {tool: filter, input: revenue, where: order_date >= DATE '2026-01-01'}
      by_region: {tool: summarize, input: this_year, group_by: [region], measures: {revenue: {sum: revenue}, orders: {count_distinct: order_id}}}
      ranked: {tool: sort, input: by_region, by: {revenue: desc}}
    layout:
      lines: [40, 60]
      orders: [40, 180.5]
    """  # noqa: E501
)


def wf(steps: dict, **top) -> Workflow:
    return workflow_from_data(
        {"name": "t", "version": 1, "connection": "local", "steps": steps, **top}
    )


# ---------------------------------------------------------------- YAML round trip


def test_example_loads_and_dumps_back_to_the_same_text() -> None:
    workflow = load_workflow_text(EXAMPLE)
    assert list(workflow.steps) == [
        "lines", "orders", "customers", "with_order", "with_cust",
        "revenue", "this_year", "by_region", "ranked",
    ]  # fmt: skip
    assert workflow.layout["orders"] == (40, 180.5)
    assert dump_workflow(workflow) == EXAMPLE


def test_dump_puts_tool_first_and_keeps_strings_safe() -> None:
    workflow = wf({"f": {"where": "a = 'x: y' AND b = '#1'", "input": "src", "tool": "filter"}})
    text = dump_workflow(workflow)
    assert "f: {tool: filter, where:" in text
    assert load_workflow_text(text) == workflow


def test_json_and_yaml_give_the_same_workflow() -> None:
    from_yaml = load_workflow_text(EXAMPLE)
    from_json = workflow_from_data(from_yaml.model_dump())
    assert from_json == from_yaml


# ---------------------------------------------------------------- top-level errors


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("name: [unclosed", "invalid YAML"),
        ("- just\n- a list\n", "must be a mapping"),
        ("name: t\nversion: 1\nconnection: local\nsteps:\n  a: {tool: input, table: demo.a}\n"
         "  a: {tool: input, table: demo.b}\n", "duplicate key 'a'"),
        ("name: t\nversion: 1\nname: u\nconnection: local\n", "duplicate key 'name'"),
        ("name: t\nversion: 2\nconnection: local\n", "version"),
        ("name: Bad Name\nversion: 1\nconnection: local\n", "name"),
        ("version: 1\nconnection: local\n", "'name' is required"),
        ("name: t\nversion: 1\nconnection: local\ncolour: red\n", "unknown field 'colour'"),
        ("name: t\nversion: 1\nconnection: local\nsteps:\n  Bad-Step: {tool: input}\n",
         "step name 'Bad-Step'"),
    ],
)  # fmt: skip
def test_invalid_files_are_rejected(text: str, message: str) -> None:
    with pytest.raises(WorkflowFormatError, match=message):
        load_workflow_text(text)


def test_python_specific_yaml_tags_are_not_executed() -> None:
    text = "name: !!python/object/apply:os.system ['echo hacked']\nversion: 1\nconnection: local\n"
    with pytest.raises(WorkflowFormatError, match="invalid YAML"):
        load_workflow_text(text)


# ---------------------------------------------------------------- step parsing


def test_parse_step_builds_typed_models() -> None:
    step, issues = parse_step(
        "j",
        {
            "tool": "join",
            "left": "a",
            "right": "b.inner",
            "keys": ["id", {"left": "x", "right": "y"}],
        },
    )
    assert issues == []
    assert isinstance(step, JoinStep)
    assert step.keys == ["id", JoinKey(left="x", right="y")]

    step, _ = parse_step(
        "s", {"tool": "summarize", "input": "a", "measures": {"n": {"count": "id"}}}
    )
    assert isinstance(step, SummarizeStep)
    assert step.measures == {"n": {"count": "id"}}


@pytest.mark.parametrize(
    ("config", "message"),
    [
        ({}, "'tool' is required"),
        ({"tool": "cross_tab", "input": "a"}, "unknown tool 'cross_tab'"),
        ({"tool": "filter", "input": "a"}, "'where' is required"),
        ({"tool": "filter", "input": "a", "where": "x > 1", "colour": "red"},
         "unknown field 'colour'"),
        ({"tool": "filter", "input": "Not A Ref", "where": "x"}, "'input'"),
        ({"tool": "select", "input": "a", "keep": ["x"], "drop": ["y"]}, "either 'keep' or 'drop'"),
        ({"tool": "select", "input": "a", "cast": {"x": "money"}}, "'cast.x'"),
        ({"tool": "formula", "input": "a", "set": {}}, "'set'"),
        ({"tool": "formula", "input": "a", "set": {"x": "  "}},
         "needs a column name and an expression"),
        ({"tool": "join", "left": "a", "right": "b", "keys": []}, "'keys'"),
        ({"tool": "union", "inputs": ["a"]}, "'inputs'"),
        ({"tool": "union", "inputs": ["a", "b"], "mode": "zip"}, "'mode'"),
        ({"tool": "summarize", "input": "a"}, "set 'group_by', 'measures' or both"),
        ({"tool": "summarize", "input": "a", "measures": {"r": {"total": "x"}}},
         "'measures.r.total'"),
        ({"tool": "summarize", "input": "a", "measures": {"r": {"sum": "x", "avg": "x"}}},
         "exactly one function"),
        ({"tool": "summarize", "input": "a", "measures": {"r": "sum"}}, "'measures.r'"),
        ({"tool": "sort", "input": "a", "by": {"x": "up"}}, "'by.x'"),
        ({"tool": "input"}, "'table' is required"),
    ],
)  # fmt: skip
def test_invalid_step_configs_give_readable_issues(config: dict, message: str) -> None:
    step, issues = parse_step("s", config)
    assert step is None
    assert issues and all(i.step == "s" for i in issues)
    assert any(message in i.message for i in issues), [i.message for i in issues]


def test_split_ref() -> None:
    assert split_ref("joined") == ("joined", None)
    assert split_ref("joined.left_unmatched") == ("joined", "left_unmatched")


# ---------------------------------------------------------------- graph checks


def test_example_is_valid_and_ordered() -> None:
    checked = check_workflow(load_workflow_text(EXAMPLE))
    assert checked.ok, checked.issues
    order = checked.order
    assert order.index("with_order") > order.index("lines")
    assert order.index("with_cust") > order.index("with_order")
    assert order[-1] == "ranked"
    assert isinstance(checked.steps["this_year"], FilterStep)


def test_order_follows_inputs_not_file_order() -> None:
    checked = check_workflow(
        wf({
            "result": {"tool": "filter", "input": "src", "where": "x > 1"},
            "src": {"tool": "input", "table": "demo.sales.orders"},
        })
    )  # fmt: skip
    assert checked.ok
    assert checked.order == ["src", "result"]


def test_unknown_input_step() -> None:
    checked = check_workflow(wf({"f": {"tool": "filter", "input": "nope", "where": "x"}}))
    assert [(i.step, i.message) for i in checked.issues] == [("f", "unknown input step 'nope'")]
    assert checked.order == []


@pytest.mark.parametrize(
    ("ref", "ok"),
    [("j", True), ("j.inner", True), ("j.left_unmatched", True), ("j.right_unmatched", True),
     ("j.left", False), ("j.true", False), ("f.true", True), ("f.false", True), ("f.out", False),
     ("src.out", True), ("src.other", False)],
)  # fmt: skip
def test_ports_are_checked(ref: str, ok: bool) -> None:
    checked = check_workflow(
        wf({
            "src": {"tool": "input", "table": "demo.sales.orders"},
            "other": {"tool": "input", "table": "demo.sales.stores"},
            "j": {"tool": "join", "left": "src", "right": "other", "keys": ["store_id"]},
            "f": {"tool": "filter", "input": "src", "where": "x > 1"},
            "use": {"tool": "sort", "input": ref, "by": {"x": "asc"}},
        })
    )  # fmt: skip
    assert checked.ok is ok, checked.issues
    if not ok:
        assert "has no output" in checked.issues[0].message


def test_cycle_is_reported_on_its_steps_and_blocks_downstream() -> None:
    checked = check_workflow(
        wf({
            "a": {"tool": "filter", "input": "b", "where": "x"},
            "b": {"tool": "filter", "input": "a", "where": "x"},
            "c": {"tool": "sort", "input": "b", "by": {"x": "asc"}},
            "self": {"tool": "filter", "input": "self", "where": "x"},
            "src": {"tool": "input", "table": "demo.sales.orders"},
        })
    )  # fmt: skip
    loops = {i.step: i.message for i in checked.issues}
    assert loops["a"] == "steps form a loop: a → b → a"
    assert loops["b"] == "steps form a loop: b → a → b"
    assert loops["self"] == "steps form a loop: self → self"
    assert "c" not in loops
    assert checked.blocked == {"c"}
    assert checked.order == ["src"]


def test_broken_step_blocks_steps_after_it_but_not_others() -> None:
    checked = check_workflow(
        wf({
            "src": {"tool": "input", "table": "demo.sales.orders"},
            "bad": {"tool": "filter", "input": "src"},
            "after_bad": {"tool": "sort", "input": "bad", "by": {"x": "asc"}},
            "fine": {"tool": "sort", "input": "src", "by": {"x": "asc"}},
        })
    )  # fmt: skip
    assert [i.step for i in checked.issues] == ["bad"]
    assert checked.blocked == {"after_bad"}
    assert checked.order == ["src", "fine"]


def test_union_and_join_inputs_are_all_dependencies() -> None:
    checked = check_workflow(
        wf({
            "u": {"tool": "union", "inputs": ["a", "b", "c"]},
            "a": {"tool": "input", "table": "demo.sales.orders"},
            "b": {"tool": "input", "table": "demo.sales.orders"},
            "c": {"tool": "input", "table": "demo.sales.orders"},
        })
    )  # fmt: skip
    assert checked.order == ["a", "b", "c", "u"]


# ---------------------------------------------------------------- files


def test_save_and_load_file(tmp_path: Path) -> None:
    workflow = load_workflow_text(EXAMPLE)
    path = save_workflow_file(tmp_path, workflow)
    assert path == (tmp_path / "revenue-by-region.yaml").resolve()
    assert path.read_bytes() == EXAMPLE.encode("utf-8")  # LF line endings on every OS
    assert load_workflow_file(tmp_path, "revenue-by-region") == workflow


@pytest.mark.parametrize(
    "name", ["../evil", "..", "a/b", "a\\b", "C:evil", "/etc/passwd", "", "UPPER", "x" * 65]
)
def test_names_that_could_escape_the_folder_are_rejected(tmp_path: Path, name: str) -> None:
    with pytest.raises(WorkflowFormatError, match="invalid workflow name"):
        workflow_path(tmp_path, name)


def test_file_name_must_match_workflow_name(tmp_path: Path) -> None:
    (tmp_path / "other.yaml").write_text(EXAMPLE, encoding="utf-8")
    with pytest.raises(WorkflowFormatError, match="contains workflow 'revenue-by-region'"):
        load_workflow_file(tmp_path, "other")


# ---------------------------------------------------------------- YAML 1.1 / 1.2 safe values

TRICKY = ["no", "on", "yes", "off", "null", "1e3", "2026-01-01",
          "Y", "n", "TRUE", "False", "~", "0x1F", ".5", "-1", "+1", "1_000", "12:30",
          ".inf", ".NaN", "0o17", "0b101", "2026-01-01T10:00", "@x", "#tag", "&a", "*b",
          "!x", "%x", "|x", ">x", "`x", "- x", "? x", ": x", "'q", '"dq', "[x", "{x",
          " lead", "trail ", "a: b", "a #b", "ok_name"]  # fmt: skip
TRICKY_STEP_NAMES = ["no", "on", "yes", "off", "null", "y", "n", "true", "false"]


def tricky_workflow() -> Workflow:
    steps: dict = {}
    for i, name in enumerate(TRICKY_STEP_NAMES):
        steps[name] = (
            {"tool": "input", "table": TRICKY[i % len(TRICKY)]}
            if i == 0
            else {"tool": "select", "input": TRICKY_STEP_NAMES[i - 1], "keep": TRICKY,
                  "rename": {c: c + "_x" for c in TRICKY}, "cast": {"2026-01-01": "date"}}
        )  # fmt: skip
    steps["by"] = {
        "tool": "summarize",
        "input": "false",
        "group_by": ["no", "1e3", "2026-01-01"],
        "measures": {"on": {"sum": "yes"}, "1e3": {"count": "null"}},
    }
    steps["f"] = {"tool": "filter", "input": "by", "where": "on = 'yes' AND \"1e3\" > 0"}
    return wf(steps, description="no", layout={"no": (0, 1.5), "on": (-20, 3)})


def test_tricky_names_round_trip_unchanged() -> None:
    workflow = tricky_workflow()
    text = dump_workflow(workflow)
    assert load_workflow_text(text) == workflow
    assert check_workflow(load_workflow_text(text)).ok
    assert "&id" not in text and "*id" not in text  # no anchors or aliases


def test_plain_safe_load_reads_written_file_like_our_loader() -> None:
    text = dump_workflow(tricky_workflow())
    plain = yaml.safe_load(text)
    assert plain == tricky_workflow().model_dump(exclude_none=True) | {
        "layout": {"no": [0, 1.5], "on": [-20, 3]}
    }
    assert workflow_from_data(plain) == load_workflow_text(text)


@pytest.mark.parametrize("value", ["no", "on", "yes", "off", "null", "1e3", "2026-01-01", "~"])
def test_writer_quotes_values_that_parsers_could_misread(value: str) -> None:
    text = dump_workflow(wf({value if value.isalpha() else "s": {"tool": "input", "table": value}}))
    assert f'table: "{value}"' in text
    if value.isalpha():
        assert f'\n  "{value}": {{tool: input' in text


def test_writer_leaves_ordinary_values_unquoted() -> None:
    text = dump_workflow(load_workflow_text(EXAMPLE))
    assert "lines: {tool: input, table: demo.sales.order_lines}" in text
    assert '"' not in text


@pytest.mark.parametrize(
    ("yaml_text", "step", "message"),
    [
        ("steps:\n  no: {tool: input, table: demo.x}\n", "no",
         'step name `no` was read as a boolean; write it as "no"'),
        ("steps:\n  on: {tool: input, table: demo.x}\n", "on",
         'step name `on` was read as a boolean; write it as "on"'),
        ("steps:\n  s: {tool: input, table: yes}\n", "s",
         "'steps.s.table' value `yes` was read as a boolean; write it as \"yes\""),
        ("steps:\n  s: {tool: select, input: a, keep: [region, 2026-01-01]}\n", "s",
         "'steps.s.keep.1' value `2026-01-01` was read as a date"),
        ("steps:\n  s: {tool: select, input: a, keep: [12]}\n", "s",
         "'steps.s.keep.0' value `12` was read as a number"),
        ("steps:\n  s: {tool: select, input: a, keep: [1e3]}\n", "s",
         "'steps.s.keep.0' value `1e3` can be read as a number; write it as \"1e3\""),
        ("steps:\n  s: {tool: sort, input: a, by: {off: asc}}\n", "s",
         "key in 'steps.s.by' `off` was read as a boolean"),
        ("steps:\n  s: {tool: filter, input: a, where: true}\n", "s",
         "'steps.s.where' value `true` was read as a boolean"),
        ("steps:\n  s: {tool: filter, input: a, where: 42}\n", "s",
         "'steps.s.where' value `42` was read as a number"),
        ("steps:\n  s: {tool: filter, input: a, where: }\n", "s", "'steps.s.where' has no value"),
        ("steps:\n  s: {tool: formula, input: a, set: {null: x}}\n", "s",
         "key in 'steps.s.set' `null` was read as a null"),
        ("steps:\n  s: {tool: summarize, input: a, measures: {n: {count: ~}}}\n", "s",
         "'steps.s.measures.n.count' value `~` was read as a null"),
        ("description: yes\n", None, "'description' value `yes` was read as a boolean"),
        ("layout:\n  no: [1, 2]\n", None, 'step name `no` was read as a boolean'),
        ("layout:\n  a: [x, 2]\n", None, None),  # wrong type, left to the schema check
    ],
)  # fmt: skip
def test_loader_rejects_unquoted_non_text_values(
    yaml_text: str, step: str | None, message: str | None
) -> None:
    text = "name: t\nversion: 1\nconnection: local\n" + yaml_text
    with pytest.raises(WorkflowFormatError) as info:
        load_workflow_text(text)
    if message is not None:
        assert any(message in i.message and i.step == step for i in info.value.issues), [
            (i.step, i.message) for i in info.value.issues
        ]


def test_loader_accepts_the_same_values_when_quoted() -> None:
    text = (
        "name: t\nversion: 1\nconnection: local\nsteps:\n"
        '  "no": {tool: input, table: "yes"}\n'
        '  s: {tool: select, input: "no", keep: ["2026-01-01", "1e3", "~"], cast: {"12": date}}\n'
    )
    workflow = load_workflow_text(text)
    assert workflow.steps["no"] == {"tool": "input", "table": "yes"}
    assert workflow.steps["s"]["keep"] == ["2026-01-01", "1e3", "~"]
    assert check_workflow(workflow).ok


def test_version_and_layout_numbers_stay_numbers() -> None:
    workflow = load_workflow_text(EXAMPLE)
    assert workflow.version == 1
    assert workflow.layout["lines"] == (40, 60)


@pytest.mark.parametrize(
    "yaml_text",
    [
        "steps:\n  a: &cfg {tool: input, table: demo.x}\n  b: *cfg\n",
        "description: &x [*x]\n",  # refers to itself
        # "billion laughs": each level doubles the size
        "x0: &a0 [demo, demo]\n"
        + "".join(f"x{i}: &a{i} [*a{i - 1}, *a{i - 1}]\n" for i in range(1, 40)),
    ],
)
def test_anchors_and_aliases_are_rejected(yaml_text: str) -> None:
    with pytest.raises(WorkflowFormatError, match="anchors and aliases"):
        load_workflow_text("name: t\nversion: 1\nconnection: local\n" + yaml_text)


def test_example_in_format_doc_is_valid() -> None:
    doc = (Path(__file__).resolve().parents[2] / "docs" / "workflow-format.md").read_text(
        encoding="utf-8"
    )
    example = doc.split("```yaml\n", 1)[1].split("```", 1)[0]
    checked = check_workflow(load_workflow_text(example))
    assert checked.ok, checked.issues
    assert len(checked.order) == len(checked.workflow.steps)


# ---------------------------------------------------------------- fixes and quality settings

QUALITY_STEPS = {
    "customers": {
        "tool": "input", "table": "demo.sales.customers",
        "quality": {"accept": [
            {"issue": "empty:fax", "reason": "Fax is optional", "by": "Nick",
             "date": "2026-12-10"},
            {"issue": "negative:amount", "reason": "Refunds are negative"},
        ]},
    },
    "fix_region": {"tool": "formula", "input": "customers", "fixes": "customers",
                   "set": {"region": "COALESCE(region, 'Unknown')"}},
}  # fmt: skip


def test_fixes_and_accepted_issues_round_trip() -> None:
    workflow = wf(QUALITY_STEPS)
    text = dump_workflow(workflow)
    assert text.split("steps:\n", 1)[1] == indent(
        dedent(
            """\
          customers:
            tool: input
            table: demo.sales.customers
            quality:
              accept:
              - {issue: 'empty:fax', reason: Fax is optional, by: Nick, date: "2026-12-10"}
              - {issue: 'negative:amount', reason: Refunds are negative}
          fix_region: {tool: formula, input: customers, fixes: customers, set: {region: 'COALESCE(region, ''Unknown'')'}}
        """  # noqa: E501
        ),
        "  ",
    )
    assert load_workflow_text(text) == workflow
    assert yaml.safe_load(text)["steps"] == workflow.steps  # plain safe_load agrees
    checked = check_workflow(workflow)
    assert checked.ok, checked.issues
    accept = checked.steps["customers"].quality.accept
    assert [(a.issue, a.by, a.date) for a in accept] == [
        ("empty:fax", "Nick", "2026-12-10"), ("negative:amount", None, None),
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ('- {issue: "empty:fax", reason: optional, date: 2026-12-10}',
         "'steps.customers.quality.accept.0.date' value `2026-12-10` was read as a date; write "
         'it as "2026-12-10"'),
        ('- {issue: "empty:fax", reason: optional, on: "2026-12-10"}',
         "key in 'steps.customers.quality.accept.0' `on` was read as a boolean; write it "
         'as "on"'),
        ("- {issue: \"empty:fax\", reason: yes}",
         "'steps.customers.quality.accept.0.reason' value `yes` was read as a boolean"),
    ],
)  # fmt: skip
def test_loader_rejects_unquoted_dates_and_boolean_keys_in_acceptances(
    line: str, message: str
) -> None:
    text = (
        "name: t\nversion: 1\nconnection: local\nsteps:\n  customers:\n    tool: input\n"
        "    table: demo.sales.customers\n    quality:\n      accept:\n      " + line + "\n"
    )
    with pytest.raises(WorkflowFormatError) as info:
        load_workflow_text(text)
    assert any(message in i.message for i in info.value.issues), info.value.issues


@pytest.mark.parametrize(
    ("accept", "message"),
    [
        ([{"issue": "empty:fax"}], "'quality.accept.0.reason'"),
        ([{"issue": "empty:fax", "reason": "x", "date": "10-12-2026"}],
         "must be a date written as YYYY-MM-DD"),
        ([{"issue": "fax", "reason": "x"}], "'quality.accept.0.issue'"),
        ([{"issue": "empty:fax", "reason": "x"}] * 2, "the same issue is accepted twice"),
        ([{"issue": "empty:fax", "reason": "x", "on": "2026-12-10"}], "'quality.accept.0.on'"),
    ],
)  # fmt: skip
def test_invalid_acceptances(accept: list, message: str) -> None:
    step = {"tool": "input", "table": "demo.x", "quality": {"accept": accept}}
    _, issues = parse_step("s", step)
    assert any(message in f"{i.message} '{i.field}'" for i in issues), issues


@pytest.mark.parametrize(
    ("fixes", "message"),
    [
        ("nope", "'fixes' names an unknown step 'nope'"),
        ("other", "'fixes' must name a step this step reads from; it doesn't read from 'other'"),
    ],
)
def test_fixes_must_name_a_step_upstream(fixes: str, message: str) -> None:
    checked = check_workflow(wf({
        "customers": {"tool": "input", "table": "demo.x"},
        "other": {"tool": "input", "table": "demo.y"},
        "a": {"tool": "filter", "input": "customers", "where": "x > 0"},
        "fix": {"tool": "filter", "input": "a", "fixes": fixes, "where": "x > 0"},
    }))  # fmt: skip
    assert [(i.step, i.message, i.field) for i in checked.issues] == [("fix", message, "fixes")]
    # Through another step is fine.
    ok = check_workflow(wf({
        "customers": {"tool": "input", "table": "demo.x"},
        "a": {"tool": "filter", "input": "customers", "where": "x > 0"},
        "fix": {"tool": "filter", "input": "a", "fixes": "customers", "where": "x > 0"},
    }))  # fmt: skip
    assert ok.ok
