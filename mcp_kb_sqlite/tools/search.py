from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import (
    data_lines,
    deleted_mark,
    fmt_date,
    hidden_deleted_hint,
)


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
    limit = min(limit, 100)
    try:
        rows = queries.search_entries(query, ns, limit, offset)
    except Exception as e:
        return f"Search failed: {type(e).__name__}: {e}"

    if not rows:
        return "No results."

    lines = []
    for r in rows:
        when = deleted_mark(r) or f"updated: {fmt_date(r['updated_at'])}"
        lines.append(f"id={r['id']} | {r['ns']}/{r['key']}  {when}")
        lines.append(f"  {r['title']}")
        if r["snip"]:
            lines.append(f"  {r['snip']}")
        lines.extend(f"  {line}" for line in data_lines(r["marked"]))
    # A full page may be hiding deleted matches further down.
    if len(rows) == limit and not any(r["deleted_at"] for r in rows):
        live, deleted = queries.count_search_matches(query, ns)
        if deleted:
            hint = hidden_deleted_hint(rows, live, deleted)
            lines.append(f"({offset + len(rows)} of {live + deleted}){hint}")
    return "\n".join(lines)
