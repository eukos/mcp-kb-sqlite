from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import change_note


@mcp.tool()
def replace(id: int, old_string: str, new_string: str, replace_all: bool = False) -> str:
    """Targeted edit to an entry's `data` field without resending the whole value.
    old_string must match exactly against the current data. Errors if not found, or if
    it matches more than once — pass replace_all=True to replace every occurrence, or
    include more surrounding context in old_string to disambiguate a single occurrence
    (mirrors the Edit tool's semantics: self-verifying, no line-number tracking)."""
    try:
        result = queries.replace_entry(id, old_string, new_string, replace_all)
    except queries.EntryNotFound as e:
        return f"Not found: id={e.id}"
    except ValueError as e:
        return f"Error: {e}"
    return f"Replaced in: {result['ns']}/{result['key']} (id={result['id']}){change_note(result)}"
