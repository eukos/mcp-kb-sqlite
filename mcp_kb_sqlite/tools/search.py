from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import fmt_date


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
