import sqlite3

REVISION_LIMIT = 100


def _run_script(conn, script: str) -> None:
    """Execute a multi-statement script inside the caller's transaction.
    executescript() can't be used: it commits first and then autocommits each statement."""
    statement = ""
    for line in script.splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            conn.execute(statement)
            statement = ""
    if statement.strip():
        raise ValueError(f"incomplete SQL statement: {statement.strip()}")


def _migrate_v0(conn) -> None:
    """Baseline schema — single entries table with FTS on title/description/tags."""
    _run_script(conn, """
        CREATE TABLE IF NOT EXISTS db_meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS entries (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ns          TEXT NOT NULL,
            key         TEXT NOT NULL,
            title       TEXT NOT NULL,
            description TEXT,
            tags        TEXT,
            data        TEXT,
            created_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at  DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(ns, key)
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts
            USING fts5(title, description, tags, content='entries', content_rowid='id');

        CREATE TRIGGER IF NOT EXISTS entries_ai AFTER INSERT ON entries BEGIN
            INSERT INTO entries_fts(rowid, title, description, tags)
            VALUES (new.id, new.title, new.description, new.tags);
        END;

        CREATE TRIGGER IF NOT EXISTS entries_ad AFTER DELETE ON entries BEGIN
            INSERT INTO entries_fts(entries_fts, rowid, title, description, tags)
            VALUES ('delete', old.id, old.title, old.description, old.tags);
        END;

        CREATE TRIGGER IF NOT EXISTS entries_au AFTER UPDATE ON entries BEGIN
            INSERT INTO entries_fts(entries_fts, rowid, title, description, tags)
            VALUES ('delete', old.id, old.title, old.description, old.tags);
            INSERT INTO entries_fts(rowid, title, description, tags)
            VALUES (new.id, new.title, new.description, new.tags);
            UPDATE entries SET updated_at = CURRENT_TIMESTAMP WHERE id = new.id;
        END;

        CREATE TABLE IF NOT EXISTS relations (
            from_id  INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
            to_id    INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
            rel      TEXT NOT NULL,
            PRIMARY KEY (from_id, to_id, rel)
        );
    """)


def _migrate_v1(conn) -> None:
    """Add `data` to the FTS index — entry payloads become searchable, not just
    title/description/tags. FTS5 columns can't be altered in place, so the virtual
    table is dropped and recreated, then backfilled via the 'rebuild' command."""
    _run_script(conn, """
        DROP TRIGGER IF EXISTS entries_ai;
        DROP TRIGGER IF EXISTS entries_ad;
        DROP TRIGGER IF EXISTS entries_au;
        DROP TABLE IF EXISTS entries_fts;

        CREATE VIRTUAL TABLE entries_fts
            USING fts5(title, description, tags, data, content='entries', content_rowid='id');

        INSERT INTO entries_fts(entries_fts) VALUES ('rebuild');

        CREATE TRIGGER entries_ai AFTER INSERT ON entries BEGIN
            INSERT INTO entries_fts(rowid, title, description, tags, data)
            VALUES (new.id, new.title, new.description, new.tags, new.data);
        END;

        CREATE TRIGGER entries_ad AFTER DELETE ON entries BEGIN
            INSERT INTO entries_fts(entries_fts, rowid, title, description, tags, data)
            VALUES ('delete', old.id, old.title, old.description, old.tags, old.data);
        END;

        CREATE TRIGGER entries_au AFTER UPDATE ON entries BEGIN
            INSERT INTO entries_fts(entries_fts, rowid, title, description, tags, data)
            VALUES ('delete', old.id, old.title, old.description, old.tags, old.data);
            INSERT INTO entries_fts(rowid, title, description, tags, data)
            VALUES (new.id, new.title, new.description, new.tags, new.data);
            UPDATE entries SET updated_at = CURRENT_TIMESTAMP WHERE id = new.id;
        END;
    """)


def _migrate_v2(conn) -> None:
    """Entry history and soft delete. A trigger snapshots the old row into
    entry_revisions before any content change, keeping the last REVISION_LIMIT
    per entry. The current revision number is not stored: it is MAX(revision) + 1."""
    _run_script(conn, f"""
        ALTER TABLE entries ADD COLUMN deleted_at DATETIME;

        CREATE TABLE entry_revisions (
            entry_id    INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
            revision    INTEGER NOT NULL,
            ns          TEXT NOT NULL,
            key         TEXT NOT NULL,
            title       TEXT NOT NULL,
            description TEXT,
            tags        TEXT,
            data        TEXT,
            updated_at  DATETIME,
            PRIMARY KEY (entry_id, revision)
        );

        CREATE TRIGGER entries_bu_revision
        BEFORE UPDATE OF ns, key, title, description, tags, data ON entries
        WHEN old.ns IS NOT new.ns OR old.key IS NOT new.key OR old.title IS NOT new.title
          OR old.description IS NOT new.description OR old.tags IS NOT new.tags
          OR old.data IS NOT new.data
        BEGIN
            INSERT INTO entry_revisions(
                entry_id, revision, ns, key, title, description, tags, data, updated_at
            )
            SELECT old.id, COALESCE(MAX(revision), 0) + 1,
                   old.ns, old.key, old.title, old.description, old.tags, old.data,
                   old.updated_at
            FROM entry_revisions WHERE entry_id = old.id;

            DELETE FROM entry_revisions
            WHERE entry_id = old.id
              AND revision <= (
                  SELECT MAX(revision) FROM entry_revisions WHERE entry_id = old.id
              ) - {REVISION_LIMIT};
        END;
    """)


MIGRATIONS = [_migrate_v0, _migrate_v1, _migrate_v2]


def _get_schema_version(conn) -> int:
    try:
        row = conn.execute("SELECT value FROM db_meta WHERE key='schema_version'").fetchone()
        return int(row["value"]) if row else 0
    except sqlite3.OperationalError:
        return 0


def _set_schema_version(conn, version: int) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO db_meta(key, value) VALUES ('schema_version', ?)",
        (str(version),),
    )


def needs_backup(conn) -> bool:
    """True only when an existing (already-versioned) db has pending migrations —
    never for a fresh install, which has nothing worth backing up yet."""
    version = _get_schema_version(conn)
    return 0 < version < len(MIGRATIONS)


def run_migrations(conn) -> None:
    """Apply pending migrations, each in its own transaction together with its version
    bump, so a failure leaves the db at the last fully applied version."""
    for i, fn in enumerate(MIGRATIONS, start=1):
        if i <= _get_schema_version(conn):
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            # Re-read under the write lock: another process may have just migrated.
            if i > _get_schema_version(conn):
                fn(conn)
                _set_schema_version(conn, i)
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
