"""One module per tool; see base.py for what a tool provides."""

from types import ModuleType

from app.engine.tools import filter_tool, formula_tool, input_tool, select_tool, sort_tool

TOOLS: dict[str, ModuleType] = {
    "input": input_tool,
    "select": select_tool,
    "filter": filter_tool,
    "formula": formula_tool,
    "sort": sort_tool,
}
