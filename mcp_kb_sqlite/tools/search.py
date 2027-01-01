from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import entry_header, matched_in, page_footer


@mcp.tool()
def search(
    query: str,
    ns: str | None = None,
    limit: int = 10,
    offset: int = 0,
) -> str:
    """FTS5/BM25 full-text search over title, description, tags, data. Optional ns prefix filter.
    Query is raw FTS5 syntax (AND/OR/NOT, "phrases", prefix*, col:term); hyphenated/dotted
    words (read-only, 127.0.0.1) are auto-quoted. Invalid syntax returns "Search failed: ..." text.
    Deleted entries are marked [DELETED] and listed last."""
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    try:
        rows = queries.search_entries(query, ns, limit, offset)
    except Exception as e:
        return f"Search failed: {type(e).__name__}: {e}"

    if not rows:
        total = sum(queries.count_search_matches(query, ns)) if offset else 0
        return f"No results at offset={offset} — {total} total" if total else "No results."
    live, deleted = queries.count_search_matches(query, ns)

    first = rows[0]["id"]
    lines = [
        f"Best match first. Whole entry: get(id={first}). "
        f'Only some lines, any range: get(id={first}, lines="1-20")'
    ]
    for r in rows:
        lines.append(entry_header(r))
        lines.append(f"  matched in: {matched_in(r)}")
        if r["snip"]:
            lines.append(f"  snippet: {' '.join(r['snip'].split())}")
    lines.append(page_footer(rows, offset, live, deleted))
    return "\n".join(lines)
