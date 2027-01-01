from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import (
    entry_name,
    error_text,
    fmt_date,
    restore_call,
)


@mcp.tool()
def delete(id: int) -> str:
    """Delete a KB entry by id. It stays visible, marked [DELETED], and can be restored
    for 30 days; after that it is removed for good."""
    try:
        result = queries.delete_entry(id)
    except queries.EntryNotFound as e:
        return error_text(e)
    name = entry_name(result)
    if result["deleted_at"]:
        return (
            f"Already deleted on {fmt_date(result['deleted_at'])}: {name}. "
            f"Restore: {restore_call(id)}"
        )
    return f"Deleted: {name}. Restorable for {queries.RETENTION_DAYS} days: {restore_call(id)}"
