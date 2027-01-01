from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import (
    WRITE_ERRORS,
    change_note,
    entry_name,
    error_text,
)


@mcp.tool()
def replace_data(id: int, old_string: str, new_string: str, replace_all: bool = False) -> str:
    """Targeted edit to an entry's `data` field without resending the whole value.
    old_string must match exactly against the current data. Errors if not found, or if
    it matches more than once — pass replace_all=True to replace every occurrence, or
    include more surrounding context in old_string to disambiguate a single occurrence
    (mirrors the Edit tool's semantics: self-verifying, no line-number tracking)."""
    try:
        result = queries.replace_entry(id, old_string, new_string, replace_all)
    except WRITE_ERRORS as e:
        return error_text(e)
    if "saved_revision" not in result:
        return f"Unchanged: {entry_name(result)} — same content"
    matches = f"{result['matches']} match{'es' if result['matches'] != 1 else ''}"
    return f"Replaced {matches} in: {entry_name(result)}{change_note(result)}"
