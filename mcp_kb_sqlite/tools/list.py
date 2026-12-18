from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import fmt_date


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
