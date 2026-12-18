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


@mcp.tool()
def get(id: int, include_data: bool = False, revision: int | None = None) -> str:
    """Fetch a KB entry by id. Returns title, description, tags, dates and data size by default;
    pass include_data=True to also get the data payload. revision=N reads an earlier state.
    Also lists related entries."""
    try:
        row = queries.get_entry(id, revision)
    except queries.RevisionNotFound as e:
        return f"Error: {e}"
    if not row:
        return f"Not found: id={id}"
    tags = json.loads(row["tags"]) if row["tags"] else []
    tags_str = f"  tags={tags}" if tags else ""
    desc_str = f"\n{row['description']}" if row["description"] else ""
    is_old = row["revision"] != row["current_revision"]
    deleted_str = (
        f"{deleted_mark(row)} restore with {restore_call(id)}\n" if row["deleted_at"] else ""
    )
    out = (
        f"{deleted_str}"
        f"id={row['id']} | {row['ns']}/{row['key']}  {_revision_label(row)}{tags_str}"
        f"  created: {fmt_date(row['created_at'])}  updated: {fmt_date(row['updated_at'])}\n"
        f"{row['title']}{desc_str}\n"
        f"data: {len(row['data'] or '')} chars"
    )
    # Relations aren't versioned, so they'd be misleading next to an old state.
    if not is_old:
        out += _recent_relations_block(id)
    if include_data and row["data"]:
        out += f"\n\n--- data ---\n{row['data']}"
    return out
