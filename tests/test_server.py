import sqlite3
from unittest.mock import patch

import pytest

import mcp_kb_sqlite.db as db_module
from mcp_kb_sqlite.db import init_db, queries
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

# ---------- save (create) ----------

def test_save_create_success():
    with patch(
        "mcp_kb_sqlite.server.queries.create_entry",
        return_value={"id": 1, "ns": "proj/a", "key": "k1"},
    ) as m:
        result = save(ns="proj/a", key="k1", title="Title", description="d")
    m.assert_called_once_with("proj/a", "k1", "Title", "d", None, None)
    assert result == "Created: id=1 | proj/a/k1"


def test_save_create_value_error_becomes_error_message():
    with patch(
        "mcp_kb_sqlite.server.queries.create_entry",
        side_effect=ValueError("create requires ns, key, and title (or pass id to update)"),
    ):
        result = save(title="only title")
    assert result == "Error: create requires ns, key, and title (or pass id to update)"


def test_save_create_clash_becomes_error_message():
    with patch(
        "mcp_kb_sqlite.server.queries.create_entry",
        side_effect=queries.EntryClash("proj/a", "k1", 5),
    ):
        result = save(ns="proj/a", key="k1", title="T")
    assert result == "Error: id=5 | proj/a/k1 already exists — pass id=5 to update it"


# ---------- save (update) ----------

def test_save_update_success():
    with patch(
        "mcp_kb_sqlite.server.queries.update_entry",
        return_value={"id": 1, "ns": "proj/a", "key": "k1", "changed": ["description"]},
    ) as m:
        result = save(id=1, description="new")
    m.assert_called_once_with(1, None, None, None, "new", None, None)
    assert result == "Updated: id=1 | proj/a/k1 — fields: description"


def test_save_update_not_found_becomes_error_message():
    with patch(
        "mcp_kb_sqlite.server.queries.update_entry",
        side_effect=queries.EntryNotFound(7),
    ):
        result = save(id=7, description="x")
    assert result == "Not found: id=7"


def test_save_update_clash_becomes_error_message():
    with patch(
        "mcp_kb_sqlite.server.queries.update_entry",
        side_effect=queries.EntryClash("proj/a", "k1", 3),
    ):
        result = save(id=1, key="k1")
    assert result == "Error: id=3 | proj/a/k1 already exists — pass id=3 to update it"


def test_save_dispatches_to_create_when_id_is_none():
    with patch("mcp_kb_sqlite.server.queries.create_entry") as create, patch(
        "mcp_kb_sqlite.server.queries.update_entry"
    ) as update:
        create.return_value = {"id": 1, "ns": "n", "key": "k"}
        save(ns="n", key="k", title="T")
    create.assert_called_once()
    update.assert_not_called()


def test_save_dispatches_to_update_when_id_given():
    with patch("mcp_kb_sqlite.server.queries.create_entry") as create, patch(
        "mcp_kb_sqlite.server.queries.update_entry"
    ) as update:
        update.return_value = {"id": 1, "ns": "n", "key": "k", "changed": ["title"]}
        save(id=1, title="T")
    update.assert_called_once()
    create.assert_not_called()


# ---------- get ----------

def test_get_not_found():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=None):
        assert get(999) == "Not found: id=999"


_ROW = {
    "id": 1, "ns": "proj/a", "key": "k1", "title": "Title",
    "description": "Desc", "tags": '["x", "y"]', "data": "payload",
    "created_at": "2026-08-28 00:00:00", "updated_at": "2026-08-28 00:00:00",
    "revision": 1, "current_revision": 1, "oldest_revision": 1, "deleted_at": None,
}


def test_get_formats_row():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=([], 0)
    ):
        result = get(1)
    assert result.endswith("--- data ---\npayload")
    assert result.startswith("id=1 | proj/a/k1 | updated 2026-08-28 | data: 1 line, 7 chars\n")
    assert "  tags: x, y\n" in result
    assert "Desc" in result


def test_get_omits_relations_block_when_none():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=([], 0)
    ):
        result = get(1)
    assert "relations" not in result


_REL_ROWS = [
    {"rel": "see_also", "from_id": 1, "to_id": 3, "ns": "n", "key": "b",
     "title": "B", "updated_at": "2026-08-28", "direction": "outgoing", "deleted_at": None},
    {"rel": "part_of", "from_id": 2, "to_id": 1, "ns": "n", "key": "c",
     "title": "C", "updated_at": "2026-08-27", "direction": "incoming", "deleted_at": None},
]


def test_get_shows_relations_block_with_count():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=(_REL_ROWS, 2)
    ):
        result = get(1)
    assert "relations (2):" in result
    assert "  this see_also id=3 | n/b — B\n" in result
    assert "  id=2 | n/c — C: part_of this" in result


def test_get_caps_relations_and_hints_total():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations",
        return_value=(_REL_ROWS * 5, 31),
    ) as m:
        result = get(1)
    m.assert_called_once_with(1, 10)
    assert "relations (last 10 of 31 — call get_relations for all):" in result


def test_get_places_relations_before_data_behind_a_marker():
    # Relations must sit above a "--- data ---" marker, not
    # dangling after the (possibly huge) payload where it could be mistaken for content.
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=(_REL_ROWS, 2)
    ):
        result = get(1)
    relations_pos = result.index("relations (2):")
    marker_pos = result.index("--- data ---")
    payload_pos = result.index("payload")
    assert relations_pos < marker_pos < payload_pos


# ---------- search ----------

def test_search_no_results():
    with patch("mcp_kb_sqlite.server.queries.search_entries", return_value=[]):
        assert search("nothing") == "No results."


def test_search_formats_rows():
    rows = [
        {"id": 1, "ns": "proj/a", "key": "k1", "title": "Title", "updated_at": "2026-08-28", "snip": "**hit**", "marked": None, "deleted_at": None, "data": None,
         "in_title": 0, "in_description": 1, "in_tags": 0},
    ]
    with patch("mcp_kb_sqlite.server.queries.search_entries", return_value=rows), patch(
        "mcp_kb_sqlite.server.queries.count_search_matches", return_value=(1, 0)
    ):
        result = search("hit")
    assert "id=1 | proj/a/k1" in result
    assert "**hit**" in result


def test_search_caps_limit_at_100():
    with patch("mcp_kb_sqlite.server.queries.search_entries", return_value=[]) as m:
        search("q", limit=500)
    assert m.call_args[0][2] == 100


def test_search_error_is_returned_as_is_instead_of_raised():
    err = sqlite3.OperationalError('fts5: syntax error near "("')
    with patch("mcp_kb_sqlite.server.queries.search_entries", side_effect=err):
        result = search("q")
    assert result == 'Search failed: OperationalError: fts5: syntax error near "("'


@pytest.mark.parametrize("data, size, matched", [
    ("one\nneedle\nthree\n", "data: 3 lines, 17 chars", "title, data (line 2)"),
    ("needle needle", "data: 1 line, 13 chars", "title, data (line 1)"),
    ("needle\n" * 5, "data: 5 lines, 35 chars", "title, data (lines 1, 2, 3 +2 more)"),
    ("nothing here", "data: 1 line, 12 chars", "title"),
    (None, "data: empty", "title"),
])
def test_search_reports_data_size_and_where_it_matched(data, size, matched, monkeypatch, tmp_path):
    monkeypatch.setattr(db_module, "_db_path", None)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "kb.db"))
    init_db()
    save(ns="proj", key="a", title="needle", data=data)
    _hint, header, title, where, *rest = search("needle").splitlines()
    assert header.endswith(f"| {size}")
    assert title == "  title: needle"
    assert where == f"  matched in: {matched}"
    assert any(line.startswith("  snippet: ") for line in rest) is ("data (" in matched)


def test_search_pages_and_joins_a_multiline_snippet(monkeypatch, tmp_path):
    monkeypatch.setattr(db_module, "_db_path", None)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "kb.db"))
    init_db()
    for key in "abc":
        save(ns="proj", key=key, title=key, data="before\nneedle\nafter")
    first = search("needle", limit=2)
    assert first.startswith('Best match first. Whole entry: get(id=1). Only some lines, any range: get(id=1, lines="1-20")\n')
    assert "  snippet: before **needle** after\n" in first
    assert first.endswith("(1-2 of 3 — next page: offset=2)")
    assert search("needle", limit=2, offset=2).endswith("(3-3 of 3)")
    assert search("needle", offset=9) == "No results at offset=9 — 3 total"


# ---------- list ----------

def test_list_no_entries():
    with patch("mcp_kb_sqlite.server.queries.list_entries", return_value=([], 0)):
        assert list() == "No entries found."


def test_list_shows_total_when_all_shown():
    rows = [{"id": 1, "ns": "n", "key": "k", "title": "T", "updated_at": "2026-08-28", "deleted_at": None, "data": None}]
    with patch("mcp_kb_sqlite.server.queries.list_entries", return_value=(rows, 1)), patch(
        "mcp_kb_sqlite.server.queries.count_deleted", return_value=0
    ):
        result = list()
    assert "(1 total)" in result


def test_list_shows_offset_hint_when_more_remain():
    rows = [{"id": 1, "ns": "n", "key": "k", "title": "T", "updated_at": "2026-08-28", "deleted_at": None, "data": None}]
    with patch("mcp_kb_sqlite.server.queries.list_entries", return_value=(rows, 5)), patch(
        "mcp_kb_sqlite.server.queries.count_deleted", return_value=0
    ):
        result = list(limit=1)
    assert "(1-1 of 5 " in result
    assert "offset=1" in result


def test_list_caps_limit_at_100():
    with patch("mcp_kb_sqlite.server.queries.list_entries", return_value=([], 0)) as m:
        list(limit=500)
    assert m.call_args[0][1] == 100


# ---------- list_namespaces ----------

def test_list_namespaces_empty():
    with patch("mcp_kb_sqlite.server.queries.list_namespaces", return_value=[]):
        assert list_namespaces() == "No namespaces found."


def test_list_namespaces_blank_line_between_top_level_groups():
    rows = [
        {"ns": "proj/a", "cnt": 1, "deleted": 0, "last_updated": "2026-08-28"},
        {"ns": "proj/b", "cnt": 2, "deleted": 0, "last_updated": "2026-08-27"},
        {"ns": "other", "cnt": 1, "deleted": 0, "last_updated": "2026-08-26"},
    ]
    with patch("mcp_kb_sqlite.server.queries.list_namespaces", return_value=rows):
        result = list_namespaces()
    header, *groups = result.split("\n\n")
    assert header.startswith("namespaces: 3, entries: 4. Each line:")
    assert [[line.split()[0] for line in g.split("\n")] for g in groups] == [
        ["proj/a", "proj/b"], ["other"]
    ]


# ---------- relate ----------

def test_relate_add_success():
    with patch("mcp_kb_sqlite.server.queries.add_relation") as m:
        result = relate(1, 2)
    m.assert_called_once_with(1, 2, "see_also")
    assert result == "Related: id=1 see_also id=2"


def test_relate_add_not_found():
    with patch(
        "mcp_kb_sqlite.server.queries.add_relation",
        side_effect=queries.EntryNotFound(999),
    ):
        result = relate(1, 999)
    assert result == "Not found: id=999"


def test_relate_remove():
    with patch("mcp_kb_sqlite.server.queries.remove_relation", return_value=1) as m:
        result = relate(1, 2, rel=None)
    m.assert_called_once_with(1, 2)
    assert result == "Removed 1 relation between id=1 and id=2"


# ---------- get_relations ----------

def test_get_relations_empty():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_relations", return_value=[]
    ):
        assert get_relations(1) == "No relations for id=1 | proj/a/k1"


def test_get_relations_formats_outgoing_and_incoming():
    rows = [
        {"rel": "see_also", "from_id": 1, "to_id": 2, "ns": "n", "key": "b",
         "title": "B", "updated_at": "2026-08-28", "direction": "outgoing", "deleted_at": None},
        {"rel": "part_of", "from_id": 3, "to_id": 1, "ns": "n", "key": "c",
         "title": "C", "updated_at": "2026-08-28", "direction": "incoming", "deleted_at": None},
    ]
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_relations", return_value=rows
    ):
        result = get_relations(1)
    assert result.startswith("Relations of id=1 | proj/a/k1 (2):\n")
    assert "  this " in result and " id=2 | " in result
    assert "  id=3 | " in result and result.endswith(" this")


# ---------- replace ----------

def test_replace_success():
    with patch(
        "mcp_kb_sqlite.server.queries.replace_entry",
        return_value={"id": 1, "ns": "proj/a", "key": "k1", "matches": 1, "saved_revision": None},
    ) as m:
        result = replace_data(1, "old", "new")
    m.assert_called_once_with(1, "old", "new", False)
    assert result == "Replaced 1 match in: id=1 | proj/a/k1"


def test_replace_not_found_becomes_error_message():
    with patch(
        "mcp_kb_sqlite.server.queries.replace_entry",
        side_effect=queries.EntryNotFound(999),
    ):
        result = replace_data(999, "old", "new")
    assert result == "Not found: id=999"


def test_replace_value_error_becomes_error_message():
    with patch(
        "mcp_kb_sqlite.server.queries.replace_entry",
        side_effect=ValueError("old_string not found in id=1"),
    ):
        result = replace_data(1, "old", "new")
    assert result == "Error: old_string not found in id=1"


# ---------- delete ----------

def test_delete_success_says_how_to_restore():
    row = {"id": 1, "ns": "n", "key": "k", "deleted_at": None}
    with patch("mcp_kb_sqlite.server.queries.delete_entry", return_value=row):
        assert delete(1) == (
            "Deleted: id=1 | n/k. Restorable for 30 days: restore(id=1)"
        )


def test_delete_not_found():
    with patch(
        "mcp_kb_sqlite.server.queries.delete_entry", side_effect=queries.EntryNotFound(999)
    ):
        assert delete(999) == "Not found: id=999"


# ---------- get: revisions (real db) ----------

@pytest.fixture
def edited_entry(monkeypatch, tmp_path):
    """Entry 1 at revision 3: data went 'original' -> 'second edit' -> wiped."""
    monkeypatch.setattr(db_module, "_db_path", None)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "kb.db"))
    init_db()
    save(ns="proj", key="a", title="Old title", data="original")
    save(ns="proj", key="b", title="Other")
    relate(1, 2)
    save(id=1, title="New title", data="second edit")
    save(id=1, data="")


def test_get_current_shows_revision_range_and_zero_size(edited_entry):
    result = get(1)
    assert "revision: 3 (earlier: 1-2)" in result
    assert "| data: empty\n" in result
    assert "relations (1)" in result


def test_get_unedited_entry_shows_bare_revision(edited_entry):
    result = get(2)
    assert "created: " in result and ", revision: 1\n" in result
    assert "oldest" not in result


def test_get_with_one_earlier_revision_names_just_it(edited_entry):
    save(id=2, data="x")
    assert ", revision: 2 (earlier: 1)\n" in get(2)


def test_get_old_revision_returns_that_state(edited_entry):
    result = get(1, revision=1)
    assert "revision: 1 (OLD, current: 3)" in result
    assert "Old title" in result
    assert "data: 1 line, 8 chars" in result
    assert result.endswith("--- data ---\noriginal")
    assert "relations" not in result


def test_get_old_revision_shows_its_own_data_and_size(edited_entry):
    result = get(1, revision=2)
    assert "data: 1 line, 11 chars" in result
    assert result.endswith("--- data ---\nsecond edit")


def test_get_current_revision_by_number_matches_default(edited_entry):
    assert get(1, revision=3) == get(1)


@pytest.mark.parametrize("revision", [0, 4, -1])
def test_get_unknown_revision_reports_available_range(edited_entry, revision):
    assert get(1, revision=revision) == f"Error: revision {revision} not found, available: 1-3"


def test_get_revision_of_missing_entry_is_not_found(edited_entry):
    assert get(999, revision=1) == "Not found: id=999"


def test_get_reports_oldest_kept_revision_after_pruning(edited_entry):
    for i in range(100):  # 100 revisions are kept
        save(id=1, data=f"edit {i}")
    assert "revision: 103 (earlier: 3-102)" in get(1)
    assert get(1, revision=2).startswith("Error: revision 2 not found, available: 3-")


# ---------- restore and write replies (real db) ----------

def test_save_reports_size_change_and_saved_revision(edited_entry):
    assert save(id=1, data="abc") == (
        "Updated: id=1 | proj/a — fields: data; data: 0 → 3 chars; undo: restore(id=1, revision=3)"
    )


def test_save_without_data_change_omits_sizes(edited_entry):
    assert save(id=1, title="Another").endswith("fields: title; undo: restore(id=1, revision=3)")


def test_save_that_changes_nothing_saves_no_revision(edited_entry):
    assert save(id=1, title="New title") == "Unchanged: id=1 | proj/a — same content"


def test_replace_reports_size_change_and_saved_revision(edited_entry):
    save(id=1, data="hello")
    assert replace_data(1, "hello", "hi").endswith(
        "; data: 5 → 2 chars; undo: restore(id=1, revision=4)"
    )


def test_restore_brings_back_content_exactly(edited_entry):
    result = restore(1, revision=1)
    assert result == (
        "Restored revision 1 into: id=1 | proj/a; data: 0 → 8 chars; "
        "undo: restore(id=1, revision=3)"
    )
    current = get(1)
    assert "revision: 4" in current
    assert "Old title" in current
    assert current.endswith("--- data ---\noriginal")


def test_restore_can_be_undone(edited_entry):
    restore(1, revision=1)
    restore(1, revision=3)
    current = get(1)
    assert "New title" in current
    assert "| data: empty\n" in current


def test_restore_keeps_current_ns_and_key(edited_entry):
    save(id=1, ns="moved", key="elsewhere")
    restore(1, revision=1)
    assert "moved/elsewhere" in get(1)


def test_restore_of_identical_content_changes_nothing(edited_entry):
    save(id=1, ns="moved")
    assert restore(1, revision=3).endswith("same content, nothing changed")


def test_restore_current_revision_is_an_error(edited_entry):
    assert restore(1, revision=3) == "Error: revision 3 is already the current one"


def test_restore_unknown_revision_is_an_error(edited_entry):
    assert restore(1, revision=9) == "Error: revision 9 not found, available: 1-3"


def test_restore_missing_entry(edited_entry):
    assert restore(999, revision=1) == "Not found: id=999"






# ---------- soft delete (real db) ----------

@pytest.fixture
def deleted_entry(edited_entry):
    """Entry 1 (see edited_entry; related to entry 2) is deleted."""
    delete(1)


def test_delete_twice_keeps_the_first_date(deleted_entry):
    assert delete(1).startswith("Already deleted on ")


def test_get_deleted_entry_is_readable_and_marked(deleted_entry):
    result = get(1)
    header, _title, hint, *_ = result.split("\n")
    assert "| [DELETED " in header
    assert hint == "  restore with: restore(id=1)"
    assert "New title" in result


def test_get_old_revision_of_deleted_entry(deleted_entry):
    result = get(1, revision=1)
    assert "| [DELETED " in result.split("\n")[0]
    assert result.endswith("original")


def test_list_past_the_end_says_how_many_there_are(edited_entry):
    assert list(offset=50) == "No entries at offset=50 — 2 total"
    assert list(ns="nothing", offset=50) == "No entries found."


def test_list_puts_deleted_last_and_marks_it(deleted_entry):
    _hint, first, _t1, second, _t2, total = list().split("\n")
    assert first.startswith("id=2 ")
    assert "DELETED" not in first
    assert second.startswith("id=1 ")
    assert "[DELETED " in second
    assert total == "(2 total)"


def test_list_hints_where_deleted_are_when_page_hides_them(deleted_entry):
    assert list(limit=1).endswith("(1-1 of 2 — next page: offset=1) — 1 deleted, at offset=1")
    assert "[DELETED " in list(limit=1, offset=1)


def test_search_puts_deleted_last_even_if_more_relevant(deleted_entry):
    save(ns="proj", key="c", title="Unrelated", data="mentions title once among many other words")
    result = search("title")
    assert result.index("proj/c") < result.index("proj/a")
    assert "proj/a | [DELETED " in result


def test_search_hints_where_deleted_are_when_page_hides_them(deleted_entry):
    save(ns="proj", key="c", title="Another title")
    assert search("title", limit=1).endswith("(1-1 of 2 — next page: offset=1) — 1 deleted, at offset=1")


def test_search_full_page_without_deleted_matches_has_no_footer(edited_entry):
    assert "deleted" not in search("title", limit=1)


def test_list_namespaces_counts_deleted_separately(deleted_entry):
    result = list_namespaces()
    assert result.startswith("namespaces: 1, entries: 1, +1 deleted. ")
    assert "\n\nproj (1, +1 deleted) " in result


def test_relations_mark_deleted_and_put_it_last(deleted_entry):
    save(ns="proj", key="c", title="Third")
    restore(1)
    relate(2, 3)
    delete(1)
    for result in (get(2), get_relations(2)):
        assert result.index("proj/c") < result.index("proj/a")
        assert "New title  [DELETED " in result


@pytest.mark.parametrize(
    "write",
    [
        lambda: save(id=1, title="x"),
        lambda: replace_data(1, "a", "b"),
        lambda: relate(1, 2, rel="part_of"),
        lambda: relate(2, 1, rel=None),
    ],
    ids=["save", "replace", "relate", "unrelate"],
)
def test_deleted_entry_rejects_writes(deleted_entry, write):
    assert write() == "Error: id=1 is deleted — restore it first: restore(id=1)"


def test_create_over_deleted_entry_points_to_undelete(deleted_entry):
    assert save(ns="proj", key="a", title="x") == (
        "Error: id=1 | proj/a is taken by a deleted entry — "
        "restore it with restore(id=1), then update it"
    )


def test_rename_onto_deleted_entry_points_to_undelete(deleted_entry):
    assert "id=1 | proj/a is taken by a deleted entry" in save(id=2, key="a")


def test_undelete_brings_back_content_history_and_relations(deleted_entry):
    assert restore(1) == "Undeleted: id=1 | proj/a"
    result = get(1)
    assert "DELETED" not in result
    assert "revision: 3 (earlier: 1-2)" in result
    assert "relations (1)" in result


def test_undelete_of_live_entry_is_an_error(edited_entry):
    assert restore(1) == "Error: id=1 is not deleted — to undo edits: restore(id=1, revision=N)"


def test_undelete_missing_entry(edited_entry):
    assert restore(999) == "Not found: id=999"


def test_restore_revision_of_deleted_entry_undeletes_and_rolls_back(deleted_entry):
    result = restore(1, revision=1)
    assert result.startswith("Undeleted and restored revision 1 into: id=1 | proj/a")
    current = get(1)
    assert "[DELETED" not in current
    assert current.endswith("--- data ---\noriginal")


def test_restore_unknown_revision_leaves_entry_deleted(deleted_entry):
    assert restore(1, revision=99).startswith("Error: revision 99 not found")
    assert "[DELETED" in get(1)


def test_replace_all_reports_the_number_of_matches(edited_entry):
    save(id=1, data="a a a")
    assert replace_data(1, "a", "b", replace_all=True).startswith("Replaced 3 matches in: id=1 | proj/a;")


def test_writes_that_change_nothing_say_so_and_keep_the_date(edited_entry):
    save(id=1, data="same", tags=["t"])
    before = queries.get_entry(1)
    unchanged = "Unchanged: id=1 | proj/a — same content"
    assert replace_data(1, "same", "same") == unchanged
    assert save(id=1, data="same", tags=["t"], description="") == unchanged
    assert queries.get_entry(1) == before
    assert save(id=1, data="same", title="Other").startswith("Updated: id=1 | proj/a — fields: title;")


def test_relation_replies_say_when_nothing_happened(edited_entry):
    assert get_relations(999) == "Not found: id=999"
    assert relate(1, 2) == "Unchanged: id=1 see_also id=2 already exists"
    assert relate(1, 1) == "Error: cannot relate an entry to itself"
    assert relate(2, 999, rel=None) == "Not found: id=999"
    relate(1, 2, rel=None)
    assert relate(1, 2, rel=None) == "No relations between id=1 and id=2, nothing removed"


@pytest.mark.parametrize("tool", [list, lambda **kw: search("title", **kw)])
def test_negative_limit_and_offset_do_not_return_everything(tool, tmp_path, monkeypatch):
    monkeypatch.setattr(db_module, "_db_path", None)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "kb.db"))
    init_db()
    for key in ("k1", "k2", "k3"):
        queries.create_entry("proj/a", key, "title", None, None, None)

    result = tool(limit=-1, offset=-5)

    assert result.count("proj/a/") == 1
    assert "(1-1 of 3 — next page: offset=1)" in result
