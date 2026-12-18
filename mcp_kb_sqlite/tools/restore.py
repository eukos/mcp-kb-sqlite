from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import change_note


@mcp.tool()
def restore(id: int, revision: int) -> str:
    """Undo edits: copy title, description, tags and data of an earlier revision back into
    the entry (don't retype old content). ns/key stay as they are. The state being replaced
    is saved as a revision, so a restore can be undone too."""
    try:
        result = queries.restore_entry(id, revision)
    except (ValueError, queries.RevisionNotFound) as e:
        return f"Error: {e}"
    except queries.EntryNotFound as e:
        return f"Not found: id={e.id}"
    note = change_note(result) or " — same content, nothing changed"
    return f"Restored revision {revision} into: {result['ns']}/{result['key']} (id={id}){note}"
