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
    replace,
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
    assert result == "Created: proj/a/k1 (id=1)"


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
    assert result == "Error: proj/a/k1 already exists (id=5) — pass id=5 to update it"


# ---------- save (update) ----------

def test_save_update_success():
    with patch(
        "mcp_kb_sqlite.server.queries.update_entry",
        return_value={"id": 1, "ns": "proj/a", "key": "k1", "changed": ["description"]},
    ) as m:
        result = save(id=1, description="new")
    m.assert_called_once_with(1, None, None, None, "new", None, None)
    assert result == "Updated: proj/a/k1 (id=1) — fields: description"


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
    assert result == "Error: proj/a/k1 already exists (id=3) — pass id=3 to update it"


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
    "revision": 1, "current_revision": 1, "oldest_revision": 1,
}


def test_get_formats_row_without_data_by_default():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=([], 0)
    ):
        result = get(1)
    assert "payload" not in result
    assert "tags=['x', 'y']" in result
    assert "Desc" in result


def test_get_includes_data_when_requested():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=([], 0)
    ):
        result = get(1, include_data=True)
    assert "payload" in result


def test_get_omits_relations_block_when_none():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=([], 0)
    ):
        result = get(1)
    assert "relations" not in result


_REL_ROWS = [
    {"rel": "see_also", "from_id": 1, "to_id": 3, "ns": "n", "key": "b",
     "title": "B", "updated_at": "2026-08-28", "direction": "outgoing"},
    {"rel": "part_of", "from_id": 2, "to_id": 1, "ns": "n", "key": "c",
     "title": "C", "updated_at": "2026-08-27", "direction": "incoming"},
]


def test_get_shows_relations_block_with_count():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=(_REL_ROWS, 2)
    ):
        result = get(1)
    assert "relations (2):" in result
    assert "--> id=3 | n/b — B" in result
    assert "<-- id=2 | n/c — C" in result


def test_get_caps_relations_and_hints_total():
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations",
        return_value=(_REL_ROWS * 5, 31),
    ) as m:
        result = get(1)
    m.assert_called_once_with(1, 10)
    assert "relations (last 10 of 31 — call get_relations for all):" in result


def test_get_places_relations_before_data_behind_a_marker():
    # With include_data=True, relations must sit above a "--- data ---" marker, not
    # dangling after the (possibly huge) payload where it could be mistaken for content.
    with patch("mcp_kb_sqlite.server.queries.get_entry", return_value=_ROW), patch(
        "mcp_kb_sqlite.server.queries.get_recent_relations", return_value=(_REL_ROWS, 2)
    ):
        result = get(1, include_data=True)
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
        {"id": 1, "ns": "proj/a", "key": "k1", "title": "Title", "updated_at": "2026-08-28", "snip": "**hit**"},
    ]
    with patch("mcp_kb_sqlite.server.queries.search_entries", return_value=rows):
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


# ---------- list ----------

def test_list_no_entries():
    with patch("mcp_kb_sqlite.server.queries.list_entries", return_value=([], 0)):
        assert list() == "No entries found."


def test_list_shows_total_when_all_shown():
    rows = [{"id": 1, "ns": "n", "key": "k", "title": "T", "updated_at": "2026-08-28"}]
    with patch("mcp_kb_sqlite.server.queries.list_entries", return_value=(rows, 1)):
        result = list()
    assert "(1 total)" in result


def test_list_shows_offset_hint_when_more_remain():
    rows = [{"id": 1, "ns": "n", "key": "k", "title": "T", "updated_at": "2026-08-28"}]
    with patch("mcp_kb_sqlite.server.queries.list_entries", return_value=(rows, 5)):
        result = list(limit=1)
    assert "1 of 5" in result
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
        {"ns": "proj/a", "cnt": 1, "last_updated": "2026-08-28"},
        {"ns": "proj/b", "cnt": 2, "last_updated": "2026-08-27"},
        {"ns": "other", "cnt": 1, "last_updated": "2026-08-26"},
    ]
    with patch("mcp_kb_sqlite.server.queries.list_namespaces", return_value=rows):
        result = list_namespaces()
    lines = result.split("\n")
    assert lines[0].startswith("proj/a")
    assert lines[1].startswith("proj/b")
    assert lines[2] == ""
    assert lines[3].startswith("other")


# ---------- relate ----------

def test_relate_add_success():
    with patch("mcp_kb_sqlite.server.queries.add_relation") as m:
        result = relate(1, 2)
    m.assert_called_once_with(1, 2, "see_also")
    assert result == "Related 1 --[see_also]--> 2"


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
    assert result == "Unrelated 1 <--> 2 (1 removed)"


# ---------- get_relations ----------

def test_get_relations_empty():
    with patch("mcp_kb_sqlite.server.queries.get_relations", return_value=[]):
        assert get_relations(1) == "No relations found for id=1"


def test_get_relations_formats_outgoing_and_incoming():
    rows = [
        {"rel": "see_also", "from_id": 1, "to_id": 2, "ns": "n", "key": "b",
         "title": "B", "updated_at": "2026-08-28", "direction": "outgoing"},
        {"rel": "part_of", "from_id": 3, "to_id": 1, "ns": "n", "key": "c",
         "title": "C", "updated_at": "2026-08-28", "direction": "incoming"},
    ]
    with patch("mcp_kb_sqlite.server.queries.get_relations", return_value=rows):
        result = get_relations(1)
    assert "--> id=2" in result
    assert "<-- id=3" in result


# ---------- replace ----------

def test_replace_success():
    with patch(
        "mcp_kb_sqlite.server.queries.replace_entry",
        return_value={"id": 1, "ns": "proj/a", "key": "k1"},
    ) as m:
        result = replace(1, "old", "new")
    m.assert_called_once_with(1, "old", "new", False)
    assert result == "Replaced in: proj/a/k1 (id=1)"


def test_replace_not_found_becomes_error_message():
    with patch(
        "mcp_kb_sqlite.server.queries.replace_entry",
        side_effect=queries.EntryNotFound(999),
    ):
        result = replace(999, "old", "new")
    assert result == "Not found: id=999"


def test_replace_value_error_becomes_error_message():
    with patch(
        "mcp_kb_sqlite.server.queries.replace_entry",
        side_effect=ValueError("old_string not found in id=1"),
    ):
        result = replace(1, "old", "new")
    assert result == "Error: old_string not found in id=1"


# ---------- delete ----------

def test_delete_success():
    with patch("mcp_kb_sqlite.server.queries.delete_entry", return_value=True):
        assert delete(1) == "Deleted id=1"


def test_delete_not_found():
    with patch("mcp_kb_sqlite.server.queries.delete_entry", return_value=False):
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
    assert "revision: 3 (oldest: 1)" in result
    assert "data: 0 chars" in result
    assert "relations (1)" in result


def test_get_unedited_entry_shows_bare_revision(edited_entry):
    result = get(2)
    assert "revision: 1  created" in result
    assert "oldest" not in result


def test_get_old_revision_returns_that_state(edited_entry):
    result = get(1, revision=1, include_data=True)
    assert "revision: 1 (OLD, current: 3)" in result
    assert "Old title" in result
    assert "data: 8 chars" in result
    assert result.endswith("--- data ---\noriginal")
    assert "relations" not in result


def test_get_old_revision_without_data_shows_only_size(edited_entry):
    result = get(1, revision=2)
    assert "data: 11 chars" in result
    assert "second edit" not in result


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
    assert "revision: 103 (oldest: 3)" in get(1)
    assert get(1, revision=2).startswith("Error: revision 2 not found, available: 3-")


# ---------- restore and write replies (real db) ----------

def test_save_reports_size_change_and_saved_revision(edited_entry):
    assert save(id=1, data="abc") == (
        "Updated: proj/a (id=1) — fields: data; data: 0 → 3 chars, previous saved as revision 3"
    )


def test_save_without_data_change_omits_sizes(edited_entry):
    assert save(id=1, title="Another").endswith("fields: title; previous saved as revision 3")


def test_save_that_changes_nothing_saves_no_revision(edited_entry):
    assert save(id=1, title="New title").endswith("fields: title")


def test_replace_reports_size_change_and_saved_revision(edited_entry):
    save(id=1, data="hello")
    assert replace(1, "hello", "hi").endswith(
        "; data: 5 → 2 chars, previous saved as revision 4"
    )


def test_restore_brings_back_content_exactly(edited_entry):
    result = save(id=1, restore_revision=1)
    assert result == (
        "Restored revision 1 into: proj/a (id=1); data: 0 → 8 chars, "
        "previous saved as revision 3"
    )
    current = get(1, include_data=True)
    assert "revision: 4" in current
    assert "Old title" in current
    assert current.endswith("--- data ---\noriginal")


def test_restore_can_be_undone(edited_entry):
    save(id=1, restore_revision=1)
    save(id=1, restore_revision=3)
    current = get(1)
    assert "New title" in current
    assert "data: 0 chars" in current


def test_restore_keeps_current_ns_and_key(edited_entry):
    save(id=1, ns="moved", key="elsewhere")
    save(id=1, restore_revision=1)
    assert "moved/elsewhere" in get(1)


def test_restore_of_identical_content_changes_nothing(edited_entry):
    save(id=1, ns="moved")
    assert save(id=1, restore_revision=3).endswith("same content, nothing changed")


def test_restore_current_revision_is_an_error(edited_entry):
    assert save(id=1, restore_revision=3) == "Error: revision 3 is already the current one"


def test_restore_unknown_revision_is_an_error(edited_entry):
    assert save(id=1, restore_revision=9) == "Error: revision 9 not found, available: 1-3"


def test_restore_missing_entry(edited_entry):
    assert save(id=999, restore_revision=1) == "Not found: id=999"


@pytest.mark.parametrize("extra", [{"data": "x"}, {"title": "x"}, {"ns": "x"}, {"tags": []}])
def test_restore_rejects_other_fields(edited_entry, extra):
    assert save(id=1, restore_revision=1, **extra).startswith("Error: restore_revision")
    assert "revision: 3" in get(1)


def test_restore_requires_id(edited_entry):
    assert save(restore_revision=1).startswith("Error: restore_revision")
