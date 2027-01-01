from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import (
    WRITE_ERRORS,
    change_note,
    entry_name,
    error_text,
)


@mcp.tool()
def restore(id: int, revision: int | None = None) -> str:
    """Undo a delete or edits. restore(id) brings back a deleted entry. restore(id,
    revision=N) copies title, description, tags and data of revision N back into the entry
    (don't retype old content), undeleting it if needed. ns/key stay as they are. The
    state being replaced is saved as a revision, so a restore can be undone too."""
    try:
        result = queries.restore_entry(id, revision)
    except WRITE_ERRORS as e:
        return error_text(e)
    name = entry_name(result)
    if revision is None:
        return f"Undeleted: {name}"
    action = "Undeleted and restored" if result["undeleted"] else "Restored"
    unchanged = " — same content" if result["undeleted"] else " — same content, nothing changed"
    note = change_note(result) or unchanged
    return f"{action} revision {revision} into: {name}{note}"
