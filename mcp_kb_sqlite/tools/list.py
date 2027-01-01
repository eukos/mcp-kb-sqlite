from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import entry_header, fmt_date, page_footer


@mcp.tool()
def list(
    ns: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> str:
    """List entries (id, ns/key, title, updated_at). Optionally filter by ns prefix.
    Deleted entries are marked [DELETED] and listed last."""
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    rows, total = queries.list_entries(ns, limit, offset)

    if not rows:
        if total:
            return f"No entries at offset={offset} — {total} total"
        return "No entries found."

    lines = [f"Most recently updated first. Open an entry: get(id={rows[0]['id']})"]
    lines += [entry_header(r) for r in rows]
    deleted = queries.count_deleted(ns)
    lines.append(page_footer(rows, offset, total - deleted, deleted))
    return "\n".join(lines)


@mcp.tool()
def list_namespaces() -> str:
    """List all namespaces with entry counts and last-updated date.
    Use this first to discover available projects/topics before calling search or list."""
    rows = queries.list_namespaces()

    if not rows:
        return "No namespaces found."

    total = sum(r["cnt"] for r in rows)
    total_deleted = sum(r["deleted"] for r in rows)
    deleted_total = f", +{total_deleted} deleted" if total_deleted else ""
    lines = [
        f"namespaces: {len(rows)}, entries: {total}{deleted_total}. "
        "Each line: ns (entries in exactly this ns) last change.",
        'ns= in search/list also includes sub-namespaces: ns="a" covers a/*.',
    ]
    prev_top = None
    for r in rows:
        top = r["ns"].split("/")[0]
        if top != prev_top:
            lines.append("")
            prev_top = top
        deleted = f", +{r['deleted']} deleted" if r["deleted"] else ""
        lines.append(f"{r['ns']} ({r['cnt']}{deleted}) {fmt_date(r['last_updated'])}")
    return "\n".join(lines)
