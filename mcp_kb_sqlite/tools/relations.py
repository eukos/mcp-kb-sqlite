from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import WRITE_ERRORS, error_text, relation_lines


@mcp.tool()
def relate(from_id: int, to_id: int, rel: str | None = "see_also") -> str:
    """Create or remove a typed relation between two entries.
    rel given or omitted (default: see_also) → add relation (INSERT OR IGNORE). Not validated —
    pick freely, but prefer these for consistency: see_also, part_of, caused_by, example_of.
    rel explicitly null → delete all relations between the pair (both directions)."""
    try:
        if rel is not None:
            queries.add_relation(from_id, to_id, rel)
            return f"Related {from_id} --[{rel}]--> {to_id}"
        removed = queries.remove_relation(from_id, to_id)
    except WRITE_ERRORS as e:
        return error_text(e)
    return f"Unrelated {from_id} <--> {to_id} ({removed} removed)"


@mcp.tool()
def get_relations(id: int) -> str:
    """Get all entries related to a given entry id (both directions)."""
    rows = queries.get_relations(id)

    if not rows:
        return f"No relations found for id={id}"

    return f"Relations for id={id}:\n{relation_lines(rows)}"
