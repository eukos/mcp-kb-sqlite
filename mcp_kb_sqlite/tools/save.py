from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries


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
    try:
        if id is None:
            result = queries.create_entry(ns, key, title, description, tags, data)
            return f"Created: {result['ns']}/{result['key']} (id={result['id']})"
        result = queries.update_entry(id, ns, key, title, description, tags, data)
        changed = ", ".join(result["changed"])
        return f"Updated: {result['ns']}/{result['key']} (id={result['id']}) — fields: {changed}"
    except ValueError as e:
        return f"Error: {e}"
    except queries.EntryNotFound as e:
        return f"Not found: id={e.id}"
    except queries.EntryClash as e:
        return f"Error: {e.ns}/{e.key} already exists (id={e.id}) — pass id={e.id} to update it"
