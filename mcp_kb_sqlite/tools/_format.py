"""Text formatting shared by the tools."""

from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._outline import split_lines


def fmt_date(ts: str | None) -> str:
    return ts[:10] if ts else "?"


# How many matching line numbers a search result names before summarizing the rest.
MATCH_LINES_SHOWN = 3


def data_lines(marked: str | None) -> list[str]:
    """Where a search result matched inside `data`: its size, then the matching line
    numbers. `marked` is the data field with queries.MATCH_START before each match.
    Empty if there is no data; size only if the match is in another field."""
    if not marked:
        return []
    size = len(marked) - marked.count(queries.MATCH_START) - marked.count(queries.MATCH_END)
    lines = split_lines(marked)
    matching = [n for n, line in enumerate(lines, start=1) if queries.MATCH_START in line]
    out = [f"data: {size} chars, {len(lines)} lines"]
    if matching:
        shown = ", ".join(str(n) for n in matching[:MATCH_LINES_SHOWN])
        hidden = len(matching) - MATCH_LINES_SHOWN
        more = f" (+{hidden} more)" if hidden > 0 else ""
        out.append(f"data lines: {shown}{more}")
    return out


def deleted_mark(row) -> str:
    return f"[DELETED {fmt_date(row['deleted_at'])}]" if row["deleted_at"] else ""


def restore_call(id: int) -> str:
    return f"restore(id={id})"


def hidden_deleted_hint(rows, live: int, deleted: int) -> str:
    """For a page with more results after it: say where the deleted ones are, if none
    made it onto this page."""
    if not deleted or any(r["deleted_at"] for r in rows):
        return ""
    return f" — {deleted} deleted, at offset={live}"


def error_text(e: Exception) -> str:
    if isinstance(e, queries.EntryNotFound):
        return f"Not found: id={e.id}"
    if isinstance(e, queries.EntryDeleted):
        return f"Error: id={e.id} is deleted — restore it first: {restore_call(e.id)}"
    if isinstance(e, queries.EntryClash):
        if e.deleted:
            return (
                f"Error: {e.ns}/{e.key} belongs to a deleted entry (id={e.id}) — "
                f"restore it with {restore_call(e.id)}, then update it"
            )
        return f"Error: {e.ns}/{e.key} already exists (id={e.id}) — pass id={e.id} to update it"
    return f"Error: {e}"


WRITE_ERRORS = (
    ValueError,
    queries.EntryNotFound,
    queries.EntryDeleted,
    queries.EntryClash,
    queries.RevisionNotFound,
)


RECENT_RELATION_LIMIT = 10


def relation_lines(rows) -> str:
    lines = []
    for r in rows:
        arrow = "-->" if r["direction"] == "outgoing" else "<--"
        other_id = r["to_id"] if r["direction"] == "outgoing" else r["from_id"]
        when = deleted_mark(r) or f"(updated: {fmt_date(r['updated_at'])})"
        lines.append(
            f"  [{r['rel']}] {arrow} id={other_id} | {r['ns']}/{r['key']} — {r['title']}  {when}"
        )
    return "\n".join(lines)


def change_note(result: dict, data_changed: bool = True) -> str:
    """Tail of a write reply, so a destructive edit is visible and easy to undo."""
    saved = result.get("saved_revision")
    if saved is None:
        return ""
    sizes = (
        f"data: {result['data_before']} → {result['data_after']} chars; "
        if data_changed
        else ""
    )
    return f"; {sizes}undo: restore(id={result['id']}, revision={saved})"
