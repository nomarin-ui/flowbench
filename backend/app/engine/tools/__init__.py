"""One module per tool; see base.py for what a tool provides."""

from types import ModuleType

from app.engine.tools import (
    dashboard_tool,
    filter_tool,
    formula_tool,
    input_tool,
    join_tool,
    select_tool,
    sort_tool,
    summarize_tool,
    union_tool,
    unique_tool,
)

TOOLS: dict[str, ModuleType] = {
    "input": input_tool,
    "select": select_tool,
    "filter": filter_tool,
    "formula": formula_tool,
    "join": join_tool,
    "union": union_tool,
    "summarize": summarize_tool,
    "sort": sort_tool,
    "unique": unique_tool,
    "dashboard": dashboard_tool,
}
