import json

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase
from pydantic import ConfigDict

from mcp_kb_sqlite.db import init_db, queries

# Tool argument models otherwise silently drop unknown fields (pydantic's default
# extra="ignore"), so a misnamed param (e.g. "payload" instead of "data") looks
# like a successful call instead of erroring. Forbid extras for every @mcp.tool()
# defined below — must run before those decorators execute.
ArgModelBase.model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

mcp = MCPServer("mcp-kb-sqlite", instructions="Project knowledge base — search here before querying external sources; store cross-service architecture facts, investigation findings, and patterns worth preserving across sessions. Tools: search, save, get, list, relate, replace, delete.")


def _fmt_date(ts: str | None) -> str:
    return ts[:10] if ts else "?"


def _deleted_mark(row) -> str:
    return f"[DELETED {_fmt_date(row['deleted_at'])}]" if row["deleted_at"] else ""


def _undelete_call(id: int) -> str:
    return f"save(id={id}, undelete=True)"


def _hidden_deleted_hint(rows, live: int, deleted: int) -> str:
    """For a page with more results after it: say where the deleted ones are, if none
    made it onto this page."""
    if not deleted or any(r["deleted_at"] for r in rows):
        return ""
    return f" — {deleted} deleted, at offset={live}"


def _error_text(e: Exception) -> str:
    if isinstance(e, queries.EntryNotFound):
        return f"Not found: id={e.id}"
    if isinstance(e, queries.EntryDeleted):
        return f"Error: id={e.id} is deleted — restore it first: {_undelete_call(e.id)}"
    if isinstance(e, queries.EntryClash):
        if e.deleted:
            return (
                f"Error: {e.ns}/{e.key} belongs to a deleted entry (id={e.id}) — "
                f"restore it with {_undelete_call(e.id)}, then update it"
            )
        return f"Error: {e.ns}/{e.key} already exists (id={e.id}) — pass id={e.id} to update it"
    return f"Error: {e}"


_WRITE_ERRORS = (
    ValueError,
    queries.EntryNotFound,
    queries.EntryDeleted,
    queries.EntryClash,
    queries.RevisionNotFound,
)


RECENT_RELATION_LIMIT = 10


def _relation_lines(rows) -> str:
    lines = []
    for r in rows:
        arrow = "-->" if r["direction"] == "outgoing" else "<--"
        other_id = r["to_id"] if r["direction"] == "outgoing" else r["from_id"]
        when = _deleted_mark(r) or f"(updated: {_fmt_date(r['updated_at'])})"
        lines.append(
            f"  [{r['rel']}] {arrow} id={other_id} | {r['ns']}/{r['key']} — {r['title']}  {when}"
        )
    return "\n".join(lines)


def _revision_label(row) -> str:
    revision, current, oldest = (
        row["revision"], row["current_revision"], row["oldest_revision"]
    )
    if revision != current:
        return f"revision: {revision} (OLD, current: {current})"
    if oldest != current:
        return f"revision: {revision} (oldest: {oldest})"
    return f"revision: {revision}"


def _recent_relations_block(id: int) -> str:
    rels, total = queries.get_recent_relations(id, RECENT_RELATION_LIMIT)
    if not rels:
        return ""
    if total > len(rels):
        header = f"relations (last {len(rels)} of {total} — call get_relations for all):"
    else:
        header = f"relations ({total}):"
    return f"\n{header}\n{_relation_lines(rels)}"


def _change_note(result: dict, data_changed: bool = True) -> str:
    """Tail of a write reply, so a destructive edit is visible and easy to undo."""
    saved = result.get("saved_revision")
    if saved is None:
        return ""
    sizes = (
        f"data: {result['data_before']} → {result['data_after']} chars, "
        if data_changed
        else ""
    )
    return f"; {sizes}previous saved as revision {saved}"


def _restore(id: int | None, revision: int, fields: tuple) -> str:
    if id is None or any(f is not None for f in fields):
        raise ValueError("restore_revision takes only id, no other fields")
    result = queries.restore_entry(id, revision)
    note = _change_note(result) or " — same content, nothing changed"
    return f"Restored revision {revision} into: {result['ns']}/{result['key']} (id={id}){note}"


def _undelete(id: int | None, others: tuple) -> str:
    if id is None or any(f is not None for f in others):
        raise ValueError("undelete takes only id, no other fields")
    result = queries.undelete_entry(id)
    return f"Undeleted: {result['ns']}/{result['key']} (id={id})"


def _create(*fields) -> str:
    result = queries.create_entry(*fields)
    return f"Created: {result['ns']}/{result['key']} (id={result['id']})"


def _update(id: int, *fields) -> str:
    result = queries.update_entry(id, *fields)
    changed = ", ".join(result["changed"])
    note = _change_note(result, "data" in result["changed"])
    return f"Updated: {result['ns']}/{result['key']} (id={result['id']}) — fields: {changed}{note}"


@mcp.tool()
def save(
    id: int | None = None,
    ns: str | None = None,
    key: str | None = None,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    data: str | None = None,
    restore_revision: int | None = None,
    undelete: bool = False,
) -> str:
    """Create or update a KB entry. Two modes:
    UPDATE — pass id plus only the fields you want to change. Omitted fields keep their current
    value; pass "" (or [] for tags) to clear description/tags/data. ns/key/title can be changed
    but not cleared. Errors if no entry has that id.
    CREATE — omit id and pass ns, key, and title (all three required). Errors if ns+key is taken;
    the error reports the existing id so you can re-issue it as an update.
    To undo edits, pass only id and restore_revision=N (don't retype old content).
    To bring back a deleted entry, pass only id and undelete=True.
    ns = namespace like 'project/subsystem', key = unique slug within ns.
    title: short label. description: search-hint field — write the keywords/synonyms a user
    would actually query here, not just a prose summary. tags: 3-5 keywords. data: large payload,
    retrieved via get(). FTS-indexed fields are title, description, tags, and data."""
    fields = (ns, key, title, description, tags, data)
    try:
        if undelete:
            reply = _undelete(id, (*fields, restore_revision))
        elif restore_revision is not None:
            reply = _restore(id, restore_revision, fields)
        elif id is None:
            reply = _create(*fields)
        else:
            reply = _update(id, *fields)
    except _WRITE_ERRORS as e:
        return _error_text(e)
    return reply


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
        f"{_deleted_mark(row)} restore with {_undelete_call(id)}\n" if row["deleted_at"] else ""
    )
    out = (
        f"{deleted_str}"
        f"id={row['id']} | {row['ns']}/{row['key']}  {_revision_label(row)}{tags_str}"
        f"  created: {_fmt_date(row['created_at'])}  updated: {_fmt_date(row['updated_at'])}\n"
        f"{row['title']}{desc_str}\n"
        f"data: {len(row['data'] or '')} chars"
    )
    # Relations aren't versioned, so they'd be misleading next to an old state.
    if not is_old:
        out += _recent_relations_block(id)
    if include_data and row["data"]:
        out += f"\n\n--- data ---\n{row['data']}"
    return out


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
        when = _deleted_mark(r) or f"updated: {_fmt_date(r['updated_at'])}"
        lines.append(f"id={r['id']} | {r['ns']}/{r['key']}  {when}")
        lines.append(f"  {r['title']}")
        if r["snip"]:
            lines.append(f"  {r['snip']}")
    # A full page may be hiding deleted matches further down.
    if len(rows) == limit and not any(r["deleted_at"] for r in rows):
        live, deleted = queries.count_search_matches(query, ns)
        if deleted:
            hint = _hidden_deleted_hint(rows, live, deleted)
            lines.append(f"({offset + len(rows)} of {live + deleted}){hint}")
    return "\n".join(lines)


@mcp.tool()
def list(
    ns: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> str:
    """List entries (id, ns/key, title, updated_at). Optionally filter by ns prefix.
    Deleted entries are marked [DELETED] and listed last."""
    limit = min(limit, 100)
    rows, total = queries.list_entries(ns, limit, offset)

    if not rows:
        return "No entries found."

    lines = [
        f"id={r['id']} | {r['ns']}/{r['key']} | {r['title']} | "
        f"{_deleted_mark(r) or _fmt_date(r['updated_at'])}"
        for r in rows
    ]
    shown_end = offset + len(rows)
    if total > shown_end:
        deleted = queries.count_deleted(ns)
        hint = _hidden_deleted_hint(rows, total - deleted, deleted)
        lines.append(f"({shown_end} of {total} — use offset={shown_end} for more){hint}")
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
        deleted = f", +{r['deleted']} deleted" if r["deleted"] else ""
        lines.append(f"{r['ns']} ({r['cnt']}{deleted}) {_fmt_date(r['last_updated'])}")
    return "\n".join(lines)


@mcp.tool()
def relate(from_id: int, to_id: int, rel: str | None = "see_also") -> str:
    """Create or remove a typed relation between two entries.
    rel given or omitted (default: see_also) → add relation (INSERT OR IGNORE). Not validated —
    pick freely, but prefer these for consistency: see_also, part_of, caused_by, example_of.
    rel explicitly null → delete all relations between the pair (both directions)."""
    try:
        if rel is not None:
            queries.add_relation(from_id, to_id, rel)
            return f"Related {from_id} --[{rel}]--> {to_id}"
        removed = queries.remove_relation(from_id, to_id)
    except _WRITE_ERRORS as e:
        return _error_text(e)
    return f"Unrelated {from_id} <--> {to_id} ({removed} removed)"


@mcp.tool()
def get_relations(id: int) -> str:
    """Get all entries related to a given entry id (both directions)."""
    rows = queries.get_relations(id)

    if not rows:
        return f"No relations found for id={id}"

    return f"Relations for id={id}:\n{_relation_lines(rows)}"


@mcp.tool()
def replace(id: int, old_string: str, new_string: str, replace_all: bool = False) -> str:
    """Targeted edit to an entry's `data` field without resending the whole value.
    old_string must match exactly against the current data. Errors if not found, or if
    it matches more than once — pass replace_all=True to replace every occurrence, or
    include more surrounding context in old_string to disambiguate a single occurrence
    (mirrors the Edit tool's semantics: self-verifying, no line-number tracking)."""
    try:
        result = queries.replace_entry(id, old_string, new_string, replace_all)
    except _WRITE_ERRORS as e:
        return _error_text(e)
    return f"Replaced in: {result['ns']}/{result['key']} (id={result['id']}){_change_note(result)}"


@mcp.tool()
def delete(id: int) -> str:
    """Delete a KB entry by id. It stays visible, marked [DELETED], and can be restored
    for 30 days; after that it is removed for good."""
    try:
        result = queries.delete_entry(id)
    except queries.EntryNotFound as e:
        return _error_text(e)
    name = f"{result['ns']}/{result['key']} (id={id})"
    if result["deleted_at"]:
        return (
            f"Already deleted on {_fmt_date(result['deleted_at'])}: {name}. "
            f"Restore: {_undelete_call(id)}"
        )
    return f"Deleted: {name}. Restorable for {queries.RETENTION_DAYS} days: {_undelete_call(id)}"


def main() -> None:
    init_db()
    queries.purge_deleted()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
