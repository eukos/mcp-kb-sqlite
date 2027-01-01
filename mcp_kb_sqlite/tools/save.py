from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import (
    WRITE_ERRORS,
    change_note,
    entry_name,
    error_text,
)


def _create(*fields) -> str:
    result = queries.create_entry(*fields)
    return f"Created: {entry_name(result)}"


def _update(id: int, *fields) -> str:
    result = queries.update_entry(id, *fields)
    if not result["changed"]:
        return f"Unchanged: {entry_name(result)} — same content"
    changed = ", ".join(result["changed"])
    note = change_note(result, "data" in result["changed"])
    return f"Updated: {entry_name(result)} — fields: {changed}{note}"


@mcp.tool()
def save(
    id: int | None = None,
    ns: str | None = None,
    key: str | None = None,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    data: str | None = None,
) -> str:
    """Create or update a KB entry. Two modes:
    UPDATE — pass id plus only the fields you want to change. Omitted fields keep their current
    value; pass "" (or [] for tags) to clear description/tags/data. ns/key/title can be changed
    but not cleared. Errors if no entry has that id.
    CREATE — omit id and pass ns, key, and title (all three required). Errors if ns+key is taken;
    the error reports the existing id so you can re-issue it as an update.
    ns = namespace like 'project/subsystem', key = unique slug within ns.
    title: short label. description: search-hint field — write the keywords/synonyms a user
    would actually query here, not just a prose summary. tags: 3-5 keywords. data: large payload,
    retrieved via get(). FTS-indexed fields are title, description, tags, and data."""
    fields = (ns, key, title, description, tags, data)
    try:
        return _create(*fields) if id is None else _update(id, *fields)
    except WRITE_ERRORS as e:
        return error_text(e)
