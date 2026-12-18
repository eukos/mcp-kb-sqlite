import sqlite3
import threading

import pytest

from mcp_kb_sqlite.db import migrations
from mcp_kb_sqlite.db.migrations import (
    MIGRATIONS,
    _migrate_v0,
    run_migrations,
)

REVISION_LIMIT = 100


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    yield c
    c.close()


def test_creates_expected_tables(conn):
    run_migrations(conn)
    tables = {
        r["name"]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {"entries", "entries_fts", "relations", "db_meta"} <= tables


def test_entries_columns(conn):
    run_migrations(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(entries)").fetchall()}
    assert cols == {
        "id", "ns", "key", "title", "description", "tags", "data",
        "created_at", "updated_at", "deleted_at",
    }


def test_entries_ns_key_unique(conn):
    run_migrations(conn)
    conn.execute("INSERT INTO entries(ns, key, title) VALUES ('a', 'b', 'T1')")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO entries(ns, key, title) VALUES ('a', 'b', 'T2')")


def test_schema_version_set_after_migrations(conn):
    run_migrations(conn)
    row = conn.execute(
        "SELECT value FROM db_meta WHERE key='schema_version'"
    ).fetchone()
    assert row["value"] == str(len(MIGRATIONS))


def test_run_migrations_twice_is_idempotent(conn):
    run_migrations(conn)
    run_migrations(conn)  # second pass must not re-run _migrate_v0 or raise
    row = conn.execute(
        "SELECT value FROM db_meta WHERE key='schema_version'"
    ).fetchone()
    assert row["value"] == str(len(MIGRATIONS))


def test_fts_index_follows_insert_update_delete(conn):
    run_migrations(conn)
    cur = conn.execute(
        "INSERT INTO entries(ns, key, title, description, tags) "
        "VALUES ('t', 'k', 'Alpha Title', 'a description', 'x') RETURNING id"
    )
    id_ = cur.fetchone()["id"]

    hit = conn.execute(
        "SELECT rowid FROM entries_fts WHERE entries_fts MATCH 'Alpha'"
    ).fetchone()
    assert hit["rowid"] == id_

    conn.execute("UPDATE entries SET title = 'Renamed' WHERE id = ?", (id_,))
    assert conn.execute(
        "SELECT rowid FROM entries_fts WHERE entries_fts MATCH 'Alpha'"
    ).fetchone() is None
    assert conn.execute(
        "SELECT rowid FROM entries_fts WHERE entries_fts MATCH 'Renamed'"
    ).fetchone()["rowid"] == id_

    conn.execute("DELETE FROM entries WHERE id = ?", (id_,))
    assert conn.execute(
        "SELECT rowid FROM entries_fts WHERE entries_fts MATCH 'Renamed'"
    ).fetchone() is None


def test_update_trigger_bumps_updated_at(conn):
    run_migrations(conn)
    cur = conn.execute(
        "INSERT INTO entries(ns, key, title) VALUES ('t', 'k', 'T') RETURNING id, updated_at"
    )
    row = cur.fetchone()
    id_ = row["id"]

    conn.execute(
        "UPDATE entries SET updated_at = '2000-01-01 00:00:00' WHERE id = ?", (id_,)
    )
    conn.execute("UPDATE entries SET title = 'T2' WHERE id = ?", (id_,))
    new_updated_at = conn.execute(
        "SELECT updated_at FROM entries WHERE id = ?", (id_,)
    ).fetchone()["updated_at"]
    assert new_updated_at != "2000-01-01 00:00:00"


def test_relations_cascade_delete(conn):
    run_migrations(conn)
    a = conn.execute(
        "INSERT INTO entries(ns, key, title) VALUES ('t', 'a', 'A') RETURNING id"
    ).fetchone()["id"]
    b = conn.execute(
        "INSERT INTO entries(ns, key, title) VALUES ('t', 'b', 'B') RETURNING id"
    ).fetchone()["id"]
    conn.execute(
        "INSERT INTO relations(from_id, to_id, rel) VALUES (?, ?, 'see_also')", (a, b)
    )

    conn.execute("DELETE FROM entries WHERE id = ?", (a,))

    remaining = conn.execute("SELECT * FROM relations").fetchall()
    assert remaining == []


def test_get_schema_version_bootstraps_at_zero_on_fresh_db(conn):
    from mcp_kb_sqlite.db.migrations import _get_schema_version

    assert _get_schema_version(conn) == 0


def test_search_matches_data_after_v1_migration(conn):
    run_migrations(conn)
    cur = conn.execute(
        "INSERT INTO entries(ns, key, title, data) VALUES ('t', 'k', 'Title', 'needle') "
        "RETURNING id"
    )
    id_ = cur.fetchone()["id"]
    assert conn.execute(
        "SELECT rowid FROM entries_fts WHERE entries_fts MATCH 'needle'"
    ).fetchone()["rowid"] == id_


# ---------- needs_backup ----------

def test_needs_backup_false_on_fresh_db(conn):
    from mcp_kb_sqlite.db.migrations import needs_backup

    assert needs_backup(conn) is False


def test_needs_backup_false_once_fully_migrated(conn):
    from mcp_kb_sqlite.db.migrations import needs_backup

    run_migrations(conn)
    assert needs_backup(conn) is False


def test_needs_backup_true_for_existing_db_with_pending_migration(conn):
    from mcp_kb_sqlite.db.migrations import _set_schema_version, needs_backup

    _migrate_v0(conn)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS db_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    _set_schema_version(conn, 1)  # simulate a db stamped at the pre-v1 version
    assert needs_backup(conn) is True


# ---------- v2: revisions ----------

def _revisions(conn):
    return [
        (r["revision"], r["data"])
        for r in conn.execute("SELECT revision, data FROM entry_revisions ORDER BY revision")
    ]


def _insert(conn, data="v0"):
    return conn.execute(
        "INSERT INTO entries(ns, key, title, data) VALUES ('t', 'k', 'T', ?) RETURNING id",
        (data,),
    ).fetchone()["id"]


def test_update_saves_previous_content_as_revision(conn):
    run_migrations(conn)
    id_ = _insert(conn)
    conn.execute("UPDATE entries SET data = 'v1' WHERE id = ?", (id_,))
    conn.execute("UPDATE entries SET data = NULL WHERE id = ?", (id_,))
    assert _revisions(conn) == [(1, "v0"), (2, "v1")]


def test_no_revision_for_unchanged_content_or_soft_delete(conn):
    run_migrations(conn)
    id_ = _insert(conn)
    conn.execute("UPDATE entries SET data = 'v0', title = 'T' WHERE id = ?", (id_,))
    conn.execute("UPDATE entries SET deleted_at = CURRENT_TIMESTAMP WHERE id = ?", (id_,))
    assert _revisions(conn) == []


def test_only_latest_revisions_are_kept(conn):
    run_migrations(conn)
    id_ = _insert(conn)
    for i in range(1, REVISION_LIMIT + 51):
        conn.execute("UPDATE entries SET data = ? WHERE id = ?", (f"v{i}", id_))
    revisions = _revisions(conn)
    assert len(revisions) == REVISION_LIMIT
    assert revisions[0] == (51, "v50")
    assert revisions[-1] == (REVISION_LIMIT + 50, f"v{REVISION_LIMIT + 49}")


def test_revisions_cascade_delete(conn):
    run_migrations(conn)
    id_ = _insert(conn)
    conn.execute("UPDATE entries SET data = 'v1' WHERE id = ?", (id_,))
    conn.execute("DELETE FROM entries WHERE id = ?", (id_,))
    assert _revisions(conn) == []


# ---------- upgrade and failure handling ----------

def test_upgrade_from_previous_version_keeps_entries(conn, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", MIGRATIONS[:2])
        run_migrations(conn)
    id_ = _insert(conn, "needle")
    conn.commit()

    run_migrations(conn)

    row = conn.execute("SELECT data, deleted_at FROM entries WHERE id = ?", (id_,)).fetchone()
    assert (row["data"], row["deleted_at"]) == ("needle", None)
    assert conn.execute(
        "SELECT rowid FROM entries_fts WHERE entries_fts MATCH 'needle'"
    ).fetchone()["rowid"] == id_


def test_failed_migration_is_rolled_back_and_can_be_retried(conn, monkeypatch):
    run_migrations(conn)

    def broken(c):
        c.execute("ALTER TABLE entries ADD COLUMN extra TEXT")
        raise RuntimeError("boom")

    with monkeypatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", [*MIGRATIONS, broken])
        with pytest.raises(RuntimeError):
            run_migrations(conn)

    cols = {r["name"] for r in conn.execute("PRAGMA table_info(entries)")}
    assert "extra" not in cols
    assert migrations._get_schema_version(conn) == len(MIGRATIONS)


def test_concurrent_startup_applies_migration_once(tmp_path, monkeypatch):
    path = tmp_path / "kb.db"

    def connect():
        c = sqlite3.connect(path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c

    with monkeypatch.context() as m:
        m.setattr(migrations, "MIGRATIONS", MIGRATIONS[:2])
        setup = connect()
        run_migrations(setup)
        setup.close()

    errors = []
    barrier = threading.Barrier(4)

    def start():
        c = connect()
        try:
            barrier.wait()
            run_migrations(c)
        except Exception as e:
            errors.append(e)
        finally:
            c.close()

    threads = [threading.Thread(target=start) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
