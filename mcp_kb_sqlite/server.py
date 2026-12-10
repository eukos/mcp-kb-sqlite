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


RECENT_RELATION_LIMIT = 10


def _relation_lines(rows) -> str:
    lines = []
    for r in rows:
        arrow = "-->" if r["direction"] == "outgoing" else "<--"
        other_id = r["to_id"] if r["direction"] == "outgoing" else r["from_id"]
        lines.append(
            f"  [{r['rel']}] {arrow} id={other_id} | {r['ns']}/{r['key']} — {r['title']}"
            f"  (updated: {_fmt_date(r['updated_at'])})"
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
) -> str:
    """Create or update a KB entry. Two modes:
    UPDATE — pass id plus only the fields you want to change. Omitted fields keep their current
    value; pass "" (or [] for tags) to clear description/tags/data. ns/key/title can be changed
    but not cleared. Errors if no entry has that id.
    CREATE — omit id and pass ns, key, and title (all three required). Errors if ns+key is taken;
    the error reports the existing id so you can re-issue it as an update.
    To undo edits, pass only id and restore_revision=N (don't retype old content).
    ns = namespace like 'project/subsystem', key = unique slug within ns.
    title: short label. description: search-hint field — write the keywords/synonyms a user
    would actually query here, not just a prose summary. tags: 3-5 keywords. data: large payload,
    retrieved via get(). FTS-indexed fields are title, description, tags, and data."""
    fields = (ns, key, title, description, tags, data)
    try:
        if restore_revision is not None:
            reply = _restore(id, restore_revision, fields)
        elif id is None:
            reply = _create(*fields)
        else:
            reply = _update(id, *fields)
    except (ValueError, queries.RevisionNotFound) as e:
        return f"Error: {e}"
    except queries.EntryNotFound as e:
        return f"Not found: id={e.id}"
    except queries.EntryClash as e:
        return f"Error: {e.ns}/{e.key} already exists (id={e.id}) — pass id={e.id} to update it"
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
    out = (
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
        lines.append(f"id={r['id']} | {r['ns']}/{r['key']}  updated: {_fmt_date(r['updated_at'])}")
        lines.append(f"  {r['title']}")
        if r["snip"]:
            lines.append(f"  {r['snip']}")
    return "\n".join(lines)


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
        f"id={r['id']} | {r['ns']}/{r['key']} | {r['title']} | {_fmt_date(r['updated_at'])}"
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
        lines.append(f"{r['ns']} ({r['cnt']}) {_fmt_date(r['last_updated'])}")
    return "\n".join(lines)


@mcp.tool()
def relate(from_id: int, to_id: int, rel: str | None = "see_also") -> str:
    """Create or remove a typed relation between two entries.
    rel given or omitted (default: see_also) → add relation (INSERT OR IGNORE). Not validated —
    pick freely, but prefer these for consistency: see_also, part_of, caused_by, example_of.
    rel explicitly null → delete all relations between the pair (both directions)."""
    if rel is not None:
        try:
            queries.add_relation(from_id, to_id, rel)
        except queries.EntryNotFound as e:
            return f"Not found: id={e.id}"
        return f"Related {from_id} --[{rel}]--> {to_id}"
    removed = queries.remove_relation(from_id, to_id)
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
    except queries.EntryNotFound as e:
        return f"Not found: id={e.id}"
    except ValueError as e:
        return f"Error: {e}"
    return f"Replaced in: {result['ns']}/{result['key']} (id={result['id']}){_change_note(result)}"


@mcp.tool()
def delete(id: int) -> str:
    """Delete a KB entry by id."""
    if queries.delete_entry(id):
        return f"Deleted id={id}"
    return f"Not found: id={id}"


def main() -> None:
    init_db()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
