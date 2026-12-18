from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import init_db, queries
from mcp_kb_sqlite.tools._format import fmt_date, relation_lines
from mcp_kb_sqlite.tools.get import get
from mcp_kb_sqlite.tools.replace import replace
from mcp_kb_sqlite.tools.restore import restore
from mcp_kb_sqlite.tools.save import save

__all__ = [
    'delete', 'get', 'get_relations', 'list', 'list_namespaces', 'relate', 'replace', 'restore', 'save', 'search',
]


@mcp.tool()
def search(
    query: str,
    ns: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> str:
    """FTS5/BM25 full-text search over title, description, tags, data. Optional ns prefix filter.
    Query is raw FTS5 syntax (AND/OR/NOT, "phrases", prefix*, col:term); hyphenated/dotted
    words (read-only, 127.0.0.1) are auto-quoted. Invalid syntax returns "Search failed: ..." text."""
    limit = min(limit, 100)
    try:
        rows = queries.search_entries(query, ns, limit, offset)
    except Exception as e:
        return f"Search failed: {type(e).__name__}: {e}"

    if not rows:
        return "No results."

    lines = []
    for r in rows:
        lines.append(f"id={r['id']} | {r['ns']}/{r['key']}  updated: {fmt_date(r['updated_at'])}")
        lines.append(f"  {r['title']}")
        if r["snip"]:
            lines.append(f"  {r['snip']}")
    return "\n".join(lines)


@mcp.tool()
def list(
    ns: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> str:
    """List entries (id, ns/key, title, updated_at). Optionally filter by ns prefix."""
    limit = min(limit, 100)
    rows, total = queries.list_entries(ns, limit, offset)

    if not rows:
        return "No entries found."

    lines = [
        f"id={r['id']} | {r['ns']}/{r['key']} | {r['title']} | {fmt_date(r['updated_at'])}"
        for r in rows
    ]
    shown_end = offset + len(rows)
    if total > shown_end:
        lines.append(f"({shown_end} of {total} — use offset={shown_end} for more)")
    else:
        lines.append(f"({total} total)")
    return "\n".join(lines)


@mcp.tool()
def list_namespaces() -> str:
    """List all namespaces with entry counts and last-updated date.
    Use this first to discover available projects/topics before calling search or list."""
    rows = queries.list_namespaces()

    if not rows:
        return "No namespaces found."

    lines = []
    prev_top = None
    for r in rows:
        top = r["ns"].split("/")[0]
        if top != prev_top:
            if prev_top is not None:
                lines.append("")
            prev_top = top
        lines.append(f"{r['ns']} ({r['cnt']}) {fmt_date(r['last_updated'])}")
    return "\n".join(lines)


@mcp.tool()
def relate(from_id: int, to_id: int, rel: str | None = "see_also") -> str:
    """Create or remove a typed relation between two entries.
    rel given or omitted (default: see_also) → add relation (INSERT OR IGNORE). Not validated —
    pick freely, but prefer these for consistency: see_also, part_of, caused_by, example_of.
    rel explicitly null → delete all relations between the pair (both directions)."""
    if rel is not None:
        try:
            queries.add_relation(from_id, to_id, rel)
        except queries.EntryNotFound as e:
            return f"Not found: id={e.id}"
        return f"Related {from_id} --[{rel}]--> {to_id}"
    removed = queries.remove_relation(from_id, to_id)
    return f"Unrelated {from_id} <--> {to_id} ({removed} removed)"


@mcp.tool()
def get_relations(id: int) -> str:
    """Get all entries related to a given entry id (both directions)."""
    rows = queries.get_relations(id)

    if not rows:
        return f"No relations found for id={id}"

    return f"Relations for id={id}:\n{relation_lines(rows)}"


@mcp.tool()
def delete(id: int) -> str:
    """Delete a KB entry by id."""
    if queries.delete_entry(id):
        return f"Deleted id={id}"
    return f"Not found: id={id}"


def main() -> None:
    init_db()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
