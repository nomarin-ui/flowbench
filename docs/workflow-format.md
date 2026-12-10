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
  with_order: { tool: join, left: lines, right: orders, keys: [order_id] }
  with_cust:  { tool: join, left: with_order, right: customers, keys: [customer_id] }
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
| `join` | `keys`: list of `col` or `{left: a, right: b}` | `left`, `right` | `inner`, `left_unmatched`, `right_unmatched` |
| `union` | `mode`: `by_name` (default) or `by_position` | `inputs` (list, 2 or more) | `out` |
| `summarize` | `group_by` (list), `measures` (map output name → `{function: column}`) | `input` | `out` |
| `sort` | `by` (ordered map column → `asc` / `desc`) | `input` | `out` |
| `unique` | `keys` (list), `keep`: `first` (default) or `last`, `order_by` (ordered map column → `asc` / `desc`, optional) | `input` | `unique`, `duplicates` |
| `dashboard` | `title`, `date`, `filters`, `kpis`, `charts`, `table` (all optional, see below) | `inputs` (list, 1 or more) | none |

### Rules per tool

- **select**: without `keep`, all columns are kept in their original order; with `keep`,
  in the order listed. `keep` and `drop` cannot both be set. Cast types: `string`, `integer`,
  `decimal` (38 digits, 9 after the point), `double`, `boolean`, `date`, `timestamp`. A value
  that can't be converted becomes empty (NULL) rather than stopping the run; the run result
  then has a warning saying how many values in which column were affected.
- **filter**: rows where the condition is true go to `true`. Rows where it is false **or NULL**
  go to `false`, so no row is lost.
- **formula**: assignments run in order; an expression may use columns created earlier in the
  same step. Assigning to an existing column replaces it in place.
- **join**: `inner` has the matched rows, `left_unmatched` the left rows without a match and
  `right_unmatched` the right rows without a match. Join keys with the same name on both sides
  appear once. Any other right-side column whose name already exists gets the suffix `_right`;
  if that name is also taken, `_right_2`, `_right_3` and so on. Empty (NULL) keys never match.
  Keys must have the same type (numbers of different kinds are fine); a right-side row that
  matches several left rows appears once per match.
- **union**: `by_name` matches columns by name (ignoring case), fills missing ones with NULL and
  adds new columns in order of first appearance; `by_position` matches by position, takes the
  first input's names and needs the same number of columns. Numbers of different kinds are
  widened (integer → decimal → double); other type differences are an error.
- **summarize**: functions are `sum`, `avg`, `min`, `max`, `count`, `count_distinct`. `sum`
  and `avg` need a number column. `count` and `count_distinct` count non-empty values. Rows with
  an empty (NULL) group value form their own group; without `group_by` the result is one row.
  The output is sorted by the group columns (empty values last).
- **dashboard**: an end point; no step can read from it and it is not part of a run. Its
  numbers are aggregates calculated where the data lives, for the current dashboard filters.
  See [Dashboard](#dashboard) below.
- **unique**: one row per combination of `keys` (empty values count as a value) goes to
  `unique`, the other rows to `duplicates`, so no row is lost. `keep: first` keeps the first
  row in the `order_by` order, `last` the last one. Without `order_by`, rows are ordered by all
  their columns, so the result is the same on every run. Example:
  `{tool: unique, input: customers, keys: [email], order_by: {customer_id: asc}}` keeps the
  customer with the lowest id per e-mail.
- **sort**: NULLs sort last. The order applies to this step's output; later steps do not
  guarantee they keep it.

### Column names

Column names are matched without regard to case everywhere (as in DuckDB and Databricks), so
`Region` finds `region`. Within one step's output, names must differ ignoring case.

### Expressions

`where` and `set` values are single **SQL expressions**, written in DuckDB-flavoured SQL
whatever the target (the compiler translates them), so a workflow stays portable. An
Alteryx-style syntax may be added later as a translation layer.

- Exactly one expression: statements (`DROP`, `INSERT`, `SET`, `ATTACH`…), `SELECT`,
  subqueries, `;`, comments, aliases (`AS`), parameters, `*`, aggregates (use Summarize) and
  window functions are rejected.
- Every column used must exist. Names match regardless of case (like DuckDB and Databricks);
  write a name in double quotes if it has spaces or other special characters, e.g.
  `"Order Date"`. Table prefixes (`orders.region`) are not allowed.
- Operators: `+ - * / // %`, `||`, `= <> != < <= > >=`, `AND OR NOT`, `IS [NOT] NULL`,
  `IS [NOT] DISTINCT FROM`, `[NOT] IN (…)`, `BETWEEN`, `[I]LIKE`, `CASE WHEN … END`,
  `INTERVAL 7 DAY`, literals such as `'text'`, `42`, `TRUE`, `NULL`, `DATE '2026-01-01'`.
- Functions (the allowlist; more on request):

  | Group | Functions |
  | --- | --- |
  | Text | `upper` `lower` `trim` `ltrim` `rtrim` `length` `substring`/`substr` `replace` `concat` `concat_ws` `left` `right` `strpos` `starts_with` `contains` `lpad` `rpad` `split_part` `regexp_matches` `regexp_replace` |
  | Number | `abs` `round` `ceil` `floor` `sqrt` `power` `ln` `log10` `exp` `sign` `greatest` `least` |
  | Empty values | `coalesce` `ifnull` `nullif` |
  | Date | `current_date` `current_timestamp` `date_trunc` `date_diff` `extract` `year` `month` `day` `quarter` `week` `dayofweek` `strftime` `make_date` |
  | Condition, type | `if` `CASE` `cast` `try_cast` |

### Quoting: values YAML could misread

YAML parsers don't all agree on unquoted values. In YAML 1.1 (e.g. Python's PyYAML) `no`,
`yes`, `on`, `off`, `y` and `n` are booleans; in YAML 1.2 they are text. `1e3` is text to PyYAML
but a number in YAML 1.2. So that every tool reads a workflow file the same way:

- **Writing:** Flowbench puts double quotes around any text that some parser could read as a
  boolean (`yes`, `No`, `on`, `OFF`, `y`, `n`, `true`, `false`, in any case), a null (`null`,
  `~`, empty), a number (`12`, `1e3`, `.5`, `0x1F`, `12:30`, `.inf`…) or a date
  (`2026-01-01`), and around text that starts with a special character
  (`- ? : , [ ] { } # & * ! | > ' " % @` and backtick) or with or ending in a space. This
  applies to step names, column names, table names and every other text value.
- **Reading:** wherever the format expects text (step names, column names, table names,
  references, expressions…), such a value must be quoted. Unquoted, it is rejected with an
  error that says how to write it, e.g. ``step name `no` was read as a boolean; write it as
  "no"``. Values are never silently converted. The only non-text values are `version`
  (a number) and the `layout` coordinates (numbers).
- **Not supported:** duplicate keys, and YAML anchors and aliases (`&name` / `*name`).

```yaml
steps:
  "no": {tool: input, table: demo.sales.orders}          # step named no
  pick: {tool: select, input: "no", keep: ["2026-01-01", region]}
```

### Broken steps

A workflow with a broken step (missing field, unknown tool, bad reference…) can still be
loaded and saved, so work in progress is never lost. It can't be run until the problem is
fixed. Steps that read from a broken step are "blocked" rather than reported as errors.
Individual steps whose own inputs are all fine can still be previewed.

### Dashboard

```yaml
  board:
    tool: dashboard
    inputs: [this_year, customers]       # 1 or more step outputs
    title: Revenue this year             # optional
    locale: nl-NL                        # optional number format: nl-NL (default), en-GB, en-US, de-DE
    date: {column: order_date, period: month}   # optional; period: month, quarter or year
    filters: [region, segment]           # optional: filter lists at the top of the dashboard
    kpis:                                # optional: number tiles
    - {label: Revenue, measure: {sum: revenue}, format: currency}
    - {measure: {count_distinct: order_id}}
    charts:                              # optional
    - {type: bar, x: region, measure: {sum: revenue}}
    - {x: order_date, measure: {sum: revenue}, label: Revenue per month}
    table: {source: customers, columns: [name, email, region]}   # optional detail table
```

- A **measure** is `{function: column}` with the Summarize functions (`sum`, `avg`, `min`,
  `max`, `count`, `count_distinct`). `label` is optional (default e.g. "total revenue").
- `format` (KPI tiles and charts): `number` (default), `currency` (euro) or `percent` (0.061
  shows as 6,1%). Large numbers are abbreviated on tiles and axes (412k, 1,2M) with the full
  value on hover. `locale` sets the separators and the euro sign's position for the whole
  dashboard, highlights included: nl-NL `€ 412.000`, en-GB `€412,000`, de-DE `412.000 €`.
- KPI tiles, charts and the table read from the first input unless they name another one of
  the dashboard's `inputs` in `source`.
- **Charts**: `type` is `auto` (default), `bar` or `line`. `auto` draws a line over a date
  column and bars otherwise. Over a date column, values are grouped per `date.period` (month
  if no `date` is set). Bars show the 20 largest values.
- **`date`**: the date column used for the date-range filter, for line charts over time and
  for each KPI's change against the previous period. It is used in every input that has it.
- **`filters`**: columns that get a filter list. A filter (and the date range) applies to
  every input that has that column. Clicking a bar filters on that value too.
- Every column must exist in the input it is read from (in at least one input for `date` and
  `filters`); `sum` and `avg` need a number column.
- Written one line per field and per widget (rather than one line per step), so changes show
  up clearly in Git.

### Data-quality fields (any step)

Two optional fields that every step may have. Format version stays 1.

```yaml
  customers:
    tool: input
    table: demo.sales.customers
    quality:
      accept:                    # issues accepted as expected: shown, but not counted
      - {issue: "empty:fax", reason: Fax is optional, by: Nick, date: "2026-12-10"}
      - {issue: "negative:amount", reason: Refunds are negative}
  fix_region: {tool: formula, input: customers, fixes: customers, set: {region: "COALESCE(NULLIF(TRIM(region), ''), 'Unknown')"}}
```

- **`fixes: <step>`** marks a step added to fix the data of another step (here
  `customers`). That step must feed it, directly or through other fix steps. The dashboard's
  data-quality section uses it to show the score before (`customers`) and after (the last
  fix step). Renaming steps keeps it working.
- **`quality.accept`**: each entry names an issue by its id, `check:column(s)` as the
  data-quality section shows it (e.g. `empty:fax`, `negative:amount`), with a `reason`
  (required) and optionally `by` and `date` (`YYYY-MM-DD`, always quoted: an unquoted date is
  rejected). The key is `date`, not `on` (YAML 1.1 reads a bare `on` as a boolean). An
  acceptance whose issue no longer matches any check (e.g. the column was renamed) is shown
  as unused, with a warning, never silently ignored.
- A step with `quality` is written one line per field and per accepted issue.

### Not yet supported

Any other `tool` value is rejected.
