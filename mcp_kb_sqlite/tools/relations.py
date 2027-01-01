from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import (
    WRITE_ERRORS,
    entry_name,
    error_text,
    relation_lines,
)


@mcp.tool()
def relate(from_id: int, to_id: int, rel: str | None = "see_also") -> str:
    """Create or remove a typed relation between two entries.
    rel given or omitted (default: see_also) → add relation (INSERT OR IGNORE). Not validated —
    pick freely, but prefer these for consistency: see_also, part_of, caused_by, example_of.
    rel explicitly null → delete all relations between the pair (both directions)."""
    try:
        if rel is not None:
            triple = f"id={from_id} {rel} id={to_id}"
            if queries.add_relation(from_id, to_id, rel):
                return f"Related: {triple}"
            return f"Unchanged: {triple} already exists"
        removed = queries.remove_relation(from_id, to_id)
    except WRITE_ERRORS as e:
        return error_text(e)
    pair = f"between id={from_id} and id={to_id}"
    if not removed:
        return f"No relations {pair}, nothing removed"
    return f"Removed {removed} relation{'s' if removed != 1 else ''} {pair}"


@mcp.tool()
def get_relations(id: int) -> str:
    """Get all entries related to a given entry id (both directions)."""
    entry = queries.get_entry(id)
    if not entry:
        return f"Not found: id={id}"
    rows = queries.get_relations(id)

    if not rows:
        return f"No relations for {entry_name(entry)}"

    return f"Relations of {entry_name(entry)} ({len(rows)}):\n{relation_lines(rows)}"
