"""End-to-end walk through every tool against a real (temp-file) SQLite database.

Unlike tests/db/test_queries.py (unit tests on the DB layer) and tests/test_server.py
(unit tests on server.py with queries mocked), this exercises the full stack — init_db()
through the public @mcp.tool() functions in server.py — the same way an agent actually
calls them, one after another, checking each step's output before moving to the next.
"""

import pytest

import mcp_kb_sqlite.db as db_module
from mcp_kb_sqlite.db import init_db
from mcp_kb_sqlite.server import (
    delete,
    get,
    get_relations,
    list,
    list_namespaces,
    relate,
    replace_data,
    restore,
    save,
    search,
)


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch, tmp_path):
    db_module._db_path = None
    monkeypatch.setenv("DB_PATH", str(tmp_path / "kb.db"))
    init_db()
    yield
    db_module._db_path = None


def test_full_lifecycle():
    # 1. Empty database.
    assert list_namespaces() == "No namespaces found."
    assert list() == "No entries found."
    assert search("anything") == "No results."

    # 2. Create two entries in different namespaces.
    created_a = save(
        ns="proj/backend", key="auth-flow", title="Auth flow overview",
        description="OAuth token refresh and session handling",
        tags=["auth", "oauth"], data="detailed design notes",
    )
    assert created_a == "Created: id=1 | proj/backend/auth-flow"

    created_b = save(
        ns="proj/frontend", key="auth-ui", title="Login screen",
        description="Login form and OAuth redirect UI",
        tags=["auth", "ui"],
    )
    assert created_b == "Created: id=2 | proj/frontend/auth-ui"

    # 3. Creating over the same (ns, key) fails with a clean, actionable error.
    clash = save(ns="proj/backend", key="auth-flow", title="Duplicate")
    assert clash == "Error: id=1 | proj/backend/auth-flow already exists — pass id=1 to update it"

    # 4. list_namespaces shows both, grouped under their common "proj" root.
    ns_listing = list_namespaces()
    assert "proj/backend (1)" in ns_listing
    assert "proj/frontend (1)" in ns_listing

    # 5. list() shows both entries with a total footer.
    listing = list()
    assert "proj/backend/auth-flow" in listing
    assert "proj/frontend/auth-ui" in listing
    assert "(2 total)" in listing

    # 6. list(ns=...) filters by namespace prefix.
    backend_only = list(ns="proj/backend")
    assert "auth-flow" in backend_only
    assert "auth-ui" not in backend_only

    # 7. search() finds both via the shared "OAuth" keyword.
    oauth_hits = search("OAuth")
    assert "auth-flow" in oauth_hits
    assert "auth-ui" in oauth_hits

    # 8. search(ns=...) narrows to one namespace.
    frontend_hits = search("OAuth", ns="proj/frontend")
    assert "auth-ui" in frontend_hits
    assert "auth-flow" not in frontend_hits

    # 9. get() includes a small payload. No relations yet, so no relations block.
    full = get(1)
    assert "Auth flow overview" in full
    assert "detailed design notes" in full
    assert "relations" not in full

    # 10. get() on a missing id.
    assert get(999) == "Not found: id=999"

    # 11. Update entry 2 — patch description only, leave title/tags untouched.
    updated = save(id=2, description="Login form, OAuth redirect UI, and error states")
    assert updated == (
        "Updated: id=2 | proj/frontend/auth-ui — fields: description; "
        "undo: restore(id=2, revision=1)"
    )
    assert "error states" in get(2)

    # 12. relate() links the two entries.
    linked = relate(1, 2, rel="see_also")
    assert linked == "Related: id=1 see_also id=2"

    # 12b. get() now carries a relations block (1 link, total=1, under the cap).
    linked_get = get(1)
    assert "relations (1):" in linked_get
    assert "this see_also id=2 | " in linked_get

    # 13. get_relations() shows both directions from either side.
    from_1 = get_relations(1)
    assert "this see_also id=2 | " in from_1
    from_2 = get_relations(2)
    assert "id=1 | proj/backend/auth-flow — " in from_2 and ": see_also this" in from_2

    # 14. relate() to a nonexistent id fails cleanly, no partial state.
    assert relate(1, 999) == "Not found: id=999"

    # 15. Unrelate removes the link in both directions; get() drops the relations block.
    unlinked = relate(1, 2, rel=None)
    assert unlinked == "Removed 1 relation between id=1 and id=2"
    assert get_relations(1) == "No relations for id=1 | proj/backend/auth-flow"
    assert "relations" not in get(1)

    # 16. replace_data() edits data in place without resending the whole field.
    replaced = replace_data(1, "detailed design notes", "detailed design notes, revised")
    assert replaced.startswith("Replaced 1 match in: id=1 | proj/backend/auth-flow; data: ")
    assert "undo: restore(id=1, revision=" in replaced
    assert "revised" in get(1)

    # 16b. replace_data() on a missing old_string, and on an unmatched id, fail cleanly.
    assert replace_data(1, "nonexistent text", "x") == (
        "Error: old_string not found in data of id=1 — "
        "replace_data edits only data; for title, description or tags use save(id=1, ...)"
    )
    assert replace_data(999, "a", "b") == "Not found: id=999"

    # 17. delete() marks an entry; a second delete says so.
    assert delete(2).startswith("Deleted: id=2 | proj/frontend/auth-ui.")
    assert delete(2).startswith("Already deleted on ")
    assert "| [DELETED " in get(2).split("\n")[0]

    # 18. Final state: the deleted entry is still listed, last and marked.
    _hint, live, _live_title, deleted, _deleted_title, total = list().split("\n")
    assert "auth-flow" in live
    assert "auth-ui" in deleted and "[DELETED " in deleted
    assert total == "(2 total)"


def test_deleted_entry_stays_in_relations_end_to_end():
    save(ns="t", key="a", title="A")
    save(ns="t", key="b", title="B")
    relate(1, 2)

    delete(1)

    assert "t/a — A  [DELETED " in get_relations(2)


def test_recover_wiped_then_deleted_entry_end_to_end():
    save(ns="t", key="a", title="A", data="hard-won knowledge")

    # An agent wipes the data; the reply shows it and names the revision to go back to.
    wiped = save(id=1, data="")
    assert "data: 18 → 0 chars; undo: restore(id=1, revision=1)" in wiped
    assert "| data: empty\n" in get(1)

    # Check the old state, then roll back to it.
    assert get(1, revision=1).endswith("hard-won knowledge")
    assert restore(1, revision=1).startswith("Restored revision 1 into: id=1 | t/a")
    assert get(1).endswith("hard-won knowledge")

    # Delete it, find it again by search, bring it back.
    assert "restore(id=1)" in delete(1)
    assert "t/a | [DELETED " in search("knowledge")
    assert restore(1) == "Undeleted: id=1 | t/a"

    restored = get(1)
    assert "DELETED" not in restored
    assert "revision: 3 (earlier: 1-2)" in restored
    assert restored.endswith("hard-won knowledge")


def test_search_compound_words_work_with_and_without_quotes():
    save(ns="proj/a", key="k1", title="Replica setup", description="database read-only mode at 127.0.0.1")

    for q in ("read-only", "127.0.0.1", "database read-only mode", '"read-only"'):
        assert "proj/a/k1" in search(q), q


def test_search_unsupported_syntax_returns_error_text():
    save(ns="proj/a", key="k1", title="Brew gotchas")

    result = search("foo(")
    assert result.startswith("Search failed: OperationalError:")
