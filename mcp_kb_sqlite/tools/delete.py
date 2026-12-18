from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries


@mcp.tool()
def delete(id: int) -> str:
    """Delete a KB entry by id."""
    if queries.delete_entry(id):
        return f"Deleted id={id}"
    return f"Not found: id={id}"
