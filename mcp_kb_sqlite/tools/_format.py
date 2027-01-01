"""Text formatting shared by the tools."""

from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._outline import split_lines


def fmt_date(ts: str | None) -> str:
    return ts[:10] if ts else "?"


# How many matching line numbers a search result names before summarizing the rest.
MATCH_LINES_SHOWN = 3


def _data_size(data: str | None) -> str:
    if not data:
        return "data: empty"
    count = len(split_lines(data))
    return f"data: {count} line{'s' if count != 1 else ''}, {len(data)} chars"


def entry_name(row) -> str:
    """How an entry is named everywhere: id first, then its address."""
    return f"id={row['id']} | {row['ns']}/{row['key']}"


def entry_header(row) -> str:
    """The two lines that introduce an entry in list, search and get."""
    when = deleted_mark(row) or f"updated {fmt_date(row['updated_at'])}"
    return (
        f"{entry_name(row)} | {when} | {_data_size(row['data'])}\n"
        f"  title: {row['title']}"
    )


def matched_in(row) -> str:
    """Which fields of a search result matched, with the line numbers inside data."""
    fields = [name for name in ("title", "description", "tags") if row[f"in_{name}"]]
    if row["marked"]:
        numbers = [
            str(n)
            for n, line in enumerate(split_lines(row["marked"]), start=1)
            if queries.MATCH_START in line
        ]
        if numbers:
            noun = "line" if len(numbers) == 1 else "lines"
            hidden = len(numbers) - MATCH_LINES_SHOWN
            more = f" +{hidden} more" if hidden > 0 else ""
            fields.append(f"data ({noun} {', '.join(numbers[:MATCH_LINES_SHOWN])}{more})")
    return ", ".join(fields)


def deleted_mark(row) -> str:
    return f"[DELETED {fmt_date(row['deleted_at'])}]" if row["deleted_at"] else ""


def restore_call(id: int) -> str:
    return f"restore(id={id})"


def page_footer(rows, offset: int, live: int, deleted: int) -> str:
    """Last line of a page: what is shown out of how many, how to get the next page, and
    where the deleted ones are if none made it onto this one."""
    total = live + deleted
    end = offset + len(rows)
    shown = f"{offset + 1}-{end} of {total}"
    if end >= total:
        return f"({shown})" if offset else f"({total} total)"
    footer = f"({shown} — next page: offset={end})"
    if deleted and not any(r["deleted_at"] for r in rows):
        footer += f" — {deleted} deleted, at offset={live}"
    return footer


def error_text(e: Exception) -> str:
    if isinstance(e, queries.EntryNotFound):
        return f"Not found: id={e.id}"
    if isinstance(e, queries.EntryDeleted):
        return f"Error: id={e.id} is deleted — restore it first: {restore_call(e.id)}"
    if isinstance(e, queries.EntryClash):
        if e.deleted:
            return (
                f"Error: id={e.id} | {e.ns}/{e.key} is taken by a deleted entry — "
                f"restore it with {restore_call(e.id)}, then update it"
            )
        return f"Error: id={e.id} | {e.ns}/{e.key} already exists — pass id={e.id} to update it"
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
    """One sentence per relation, read left to right; "this" is the entry asked about."""
    lines = []
    for r in rows:
        outgoing = r["direction"] == "outgoing"
        other = entry_name({**dict(r), "id": r["to_id"] if outgoing else r["from_id"]})
        other += f" — {r['title']}"
        if r["deleted_at"]:
            other += f"  {deleted_mark(r)}"
        lines.append(f"  this {r['rel']} {other}" if outgoing else f"  {other}: {r['rel']} this")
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
