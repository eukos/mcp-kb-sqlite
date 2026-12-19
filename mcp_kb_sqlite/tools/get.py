import json

from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import (
    RECENT_RELATION_LIMIT,
    deleted_mark,
    fmt_date,
    relation_lines,
    restore_call,
)
from mcp_kb_sqlite.tools._outline import (
    FULL_DATA_LIMIT,
    outline,
    parse_range,
    split_lines,
)


def _revision_label(row) -> str:
    revision, current, oldest = (
        row["revision"], row["current_revision"], row["oldest_revision"]
    )
    if revision != current:
        return f"revision: {revision} (OLD, current: {current})"
    if oldest != current:
        newest_old = current - 1
        earlier = f"{oldest}-{newest_old}" if oldest != newest_old else f"{oldest}"
        return f"revision: {revision} (earlier: {earlier})"
    return f"revision: {revision}"


def _recent_relations_block(id: int) -> str:
    rels, total = queries.get_recent_relations(id, RECENT_RELATION_LIMIT)
    if not rels:
        return ""
    if total > len(rels):
        header = f"relations (last {len(rels)} of {total} — call get_relations for all):"
    else:
        header = f"relations ({total}):"
    return f"\n{header}\n{relation_lines(rels)}"


def _excerpt(row, lines: str, deleted_str: str) -> str:
    """A short header and the requested lines of data, verbatim so they fit replace_data()."""
    if not row["data"]:
        return f"Error: id={row['id']} has no data"
    all_lines = split_lines(row["data"])
    try:
        first, last = parse_range(lines, len(all_lines))
    except ValueError as e:
        return f"Error: {e}"
    body = "\n".join(all_lines[first - 1:last])
    return (
        f"{deleted_str}"
        f"id={row['id']} | {row['ns']}/{row['key']}  {_revision_label(row)}"
        f"  lines {first}-{last} of {len(all_lines)}\n\n--- data ---\n{body}"
    )


@mcp.tool()
def get(id: int, lines: str | None = None, revision: int | None = None) -> str:
    """Fetch a KB entry by id: metadata, related entries and data. Data over 5000 chars comes
    as a table of contents instead: pass lines="from-to" (or "N", "all") to read it.
    revision=N reads an earlier state."""
    try:
        row = queries.get_entry(id, revision)
    except queries.RevisionNotFound as e:
        return f"Error: {e}"
    if not row:
        return f"Not found: id={id}"
    deleted_str = (
        f"{deleted_mark(row)} restore with {restore_call(id)}\n" if row["deleted_at"] else ""
    )
    if lines is not None and lines != "all":
        return _excerpt(row, lines, deleted_str)

    tags = json.loads(row["tags"]) if row["tags"] else []
    tags_str = f"  tags={tags}" if tags else ""
    desc_str = f"\n{row['description']}" if row["description"] else ""
    data = row["data"] or ""
    count_str = f", {len(split_lines(data))} lines" if data else ""
    out = (
        f"{deleted_str}"
        f"id={row['id']} | {row['ns']}/{row['key']}  {_revision_label(row)}{tags_str}"
        f"  created: {fmt_date(row['created_at'])}  updated: {fmt_date(row['updated_at'])}\n"
        f"{row['title']}{desc_str}\n"
        f"data: {len(data)} chars{count_str}"
    )
    # Relations aren't versioned, so they'd be misleading next to an old state.
    if row["revision"] == row["current_revision"]:
        out += _recent_relations_block(id)
    if not data:
        return out
    if lines is None and len(data) > FULL_DATA_LIMIT:
        return (
            f'{out}\n\ndata not shown: pass lines="from-to" or lines="all"\n{outline(data)}'
        )
    return f"{out}\n\n--- data ---\n{data}"
