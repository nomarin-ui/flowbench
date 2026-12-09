# Flowbench workflow file format

A workflow is one YAML file in `workflows/`, named after the workflow (`<name>.yaml`). It holds
no credentials. The API accepts the same structure as JSON.

This is format **version 1**. Changing it needs the project owner's OK (see CLAUDE.md).

## Example

```yaml
name: revenue-by-region     # lowercase letters, digits and dashes; equals the file name
version: 1                  # file format version (not a revision counter; revisions come from Git)
connection: local           # connection name only; Phase 1 knows just "local" (DuckDB)
description: Revenue per region this year    # optional
steps:                      # ordered map: step name → step config
  lines:     { tool: input, table: demo.sales.order_lines }
  orders:    { tool: input, table: demo.sales.orders }
  customers: { tool: input, table: demo.sales.customers }
  with_order: { tool: join, left: lines, right: orders, on: [order_id] }
  with_cust:  { tool: join, left: with_order, right: customers, on: [customer_id] }
  revenue:   { tool: formula, input: with_cust,
               set: { revenue: "quantity * unit_price * (1 - discount)" } }
  this_year: { tool: filter, input: revenue, where: "order_date >= DATE '2026-01-01'" }
  by_region: { tool: summarize, input: this_year, group_by: [region],
               measures: { revenue: { sum: revenue }, orders: { count_distinct: order_id } } }
  ranked:    { tool: sort, input: by_region, by: { revenue: desc } }
layout:                     # optional canvas positions: step name → [x, y]
  lines: [40, 60]
```

## Top-level fields

| Field | Required | Meaning |
| --- | --- | --- |
| `name` | yes | Matches `[a-z0-9]+(-[a-z0-9]+)*`. Also the file name. |
| `version` | yes | File format version. Currently `1`. |
| `connection` | yes | Name of the connection to run on. Phase 1: `local`. |
| `description` | no | Free text. |
| `steps` | yes | Ordered map of step name → step config. Step names match `[a-z][a-z0-9_]*`. |
| `layout` | no | Canvas positions, step name → `[x, y]`. Has no effect on results. |

## References and ports

A step reads from other steps by name. Steps with more than one output are referenced as
`step.port`, e.g. `this_year.false` or `joined.left_unmatched`. A plain step name means the
step's default port (listed first below).

## Tools

| Tool | Fields | Takes input from | Ports (default first) |
| --- | --- | --- | --- |
| `input` | `table` (fully qualified, e.g. `demo.sales.orders`) | – | `out` |
| `select` | `keep` *or* `drop` (lists), `rename` (map old → new), `cast` (map column → type) | `input` | `out` |
| `filter` | `where` (expression) | `input` | `true`, `false` |
| `formula` | `set` (ordered map column → expression) | `input` | `out` |
| `join` | `on`: list of `col` or `{left: a, right: b}` | `left`, `right` | `inner`, `left_unmatched`, `right_unmatched` |
| `union` | `mode`: `by_name` (default) or `by_position` | `inputs` (list, 2 or more) | `out` |
| `summarize` | `group_by` (list), `measures` (map output name → `{function: column}`) | `input` | `out` |
| `sort` | `by` (ordered map column → `asc` / `desc`) | `input` | `out` |

### Rules per tool

- **select**: without `keep`, all columns are kept in their original order. `keep` and `drop`
  cannot both be set. Cast types: `string`, `integer`, `decimal`, `double`, `boolean`, `date`,
  `timestamp`.
- **filter**: rows where the condition is true go to `true`. Rows where it is false **or NULL**
  go to `false`, so no row is lost.
- **formula**: assignments run in order; an expression may use columns created earlier in the
  same step. Assigning to an existing column replaces it in place.
- **join**: `inner` has the matched rows, `left_unmatched` the left rows without a match and
  `right_unmatched` the right rows without a match. Join keys with the same name on both sides
  appear once. Any other right-side column whose name already exists gets the suffix `_right`;
  if that name is also taken, `_right_2`, `_right_3` and so on.
- **union**: `by_name` matches columns by name and fills missing ones with NULL; `by_position`
  matches by position and needs the same number of columns.
- **summarize**: functions are `sum`, `avg`, `min`, `max`, `count`, `count_distinct`.
- **sort**: NULLs sort last. The order applies to this step's output; later steps do not
  guarantee they keep it.

### Expressions

`where` and `set` values are single **SQL expressions** (an Alteryx-style syntax may be added
later as a translation layer). Only one expression is accepted: statements, `SELECT`,
subqueries, semicolons, table functions, aggregates and functions outside the allowlist are
rejected, and every column referenced must exist. Column names with spaces or capitals are
quoted with double quotes, e.g. `"Order Date"`.

### Not yet supported

Any other `tool` value is rejected, including `dashboard` until Phase 2.
