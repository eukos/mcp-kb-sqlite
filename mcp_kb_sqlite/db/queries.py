import json
import re
import sqlite3

from mcp_kb_sqlite.db import get_conn

# How long a deleted entry can still be restored before purge_deleted() removes it.
RETENTION_DAYS = 30

# Group 1: existing quoted phrase, passed through. Group 2: compound word joined by - . / @
# (read-only, 127.0.0.1, home/network, user@host), quoted since FTS5 rejects it as a bareword.
_FTS_COMPOUND = re.compile(r'("[^"]*")|\b(\w+(?:[-./@]\w+)+)\b')


class EntryNotFound(Exception):
    def __init__(self, id: int):
        self.id = id
        super().__init__(f"id={id}")


class EntryDeleted(Exception):
    def __init__(self, id: int):
        self.id = id
        super().__init__(f"id={id} is deleted")


class EntryClash(Exception):
    def __init__(self, ns: str, key: str, id: int, deleted: bool = False):
        self.ns = ns
        self.key = key
        self.id = id
        self.deleted = deleted
        super().__init__(f"{ns}/{key} already exists (id={id})")


class RevisionNotFound(Exception):
    def __init__(self, revision: int, oldest: int, current: int):
        self.revision = revision
        self.oldest = oldest
        self.current = current
        super().__init__(f"revision {revision} not found, available: {oldest}-{current}")


def _ns_params(ns: str | None) -> dict:
    """Params for the ns-prefix filter in read queries; no ns means no filtering."""
    return {"ns": ns or None, "ns_prefix": f"{ns}/%"}


def _clash(conn, ns: str, key: str):
    return conn.execute(
        "SELECT id, deleted_at FROM entries WHERE ns = ? AND key = ?", (ns, key)
    ).fetchone()


def _raise_if_taken(conn, ns: str, key: str) -> None:
    clash = _clash(conn, ns, key)
    if clash:
        raise EntryClash(ns, key, clash["id"], deleted=clash["deleted_at"] is not None)


def _find(conn, id: int):
    row = conn.execute(
        "SELECT id, ns, key, data, deleted_at FROM entries WHERE id = ?", (id,)
    ).fetchone()
    if not row:
        raise EntryNotFound(id)
    return row


def _find_live(conn, id: int):
    """The entry, for a write. Raises EntryNotFound, or EntryDeleted."""
    row = _find(conn, id)
    if row["deleted_at"]:
        raise EntryDeleted(id)
    return row


def create_entry(ns, key, title, description, tags, data) -> dict:
    """Insert a new entry. Raises ValueError if ns/key/title missing, EntryClash if the
    (ns, key) pair is taken. Returns {'id', 'ns', 'key'}."""
    if not ns or not key or not title:
        raise ValueError("create requires ns, key, and title (or pass id to update)")
    with get_conn() as conn:
        _lock(conn)
        _raise_if_taken(conn, ns, key)
        cur = conn.execute(
            """
            INSERT INTO entries(ns, key, title, description, tags, data)
            VALUES (?, ?, ?, ?, ?, ?)
            RETURNING id
            """,
            (ns, key, title, description, json.dumps(tags) if tags else None, data),
        )
        id_ = cur.fetchone()["id"]
    return {"id": id_, "ns": ns, "key": key}


def _lock(conn) -> None:
    """Take the write lock before reading, so what we report matches what we overwrite."""
    conn.execute("BEGIN IMMEDIATE")


def _revision_span(conn, id: int) -> tuple[int, int]:
    """(oldest, current) revision numbers of an entry."""
    span = conn.execute(
        "SELECT MIN(revision) AS oldest, MAX(revision) AS newest "
        "FROM entry_revisions WHERE entry_id = ?",
        (id,),
    ).fetchone()
    current = (span["newest"] or 0) + 1
    return span["oldest"] or current, current


def _write(conn, id: int, sql: str, params: list) -> dict:
    """Run an UPDATE of one entry and report its effect: data size before and after, and
    the revision the previous state was saved as (None if the content didn't change)."""
    size_sql = "SELECT COALESCE(LENGTH(data), 0) FROM entries WHERE id = ?"
    size_before = conn.execute(size_sql, (id,)).fetchone()[0]
    _, before = _revision_span(conn, id)
    conn.execute(sql, params)
    _, after = _revision_span(conn, id)
    return {
        "data_before": size_before,
        "data_after": conn.execute(size_sql, (id,)).fetchone()[0],
        "saved_revision": before if after != before else None,
    }


def _update_sets(ns, key, title, description, tags, data) -> tuple[list[str], list]:
    """Column assignments for the fields that were actually passed.

    A field left as None is omitted entirely; "" (or [] for tags) clears it.
    Column names come from these literals only — never from caller input.
    """
    sets: list[str] = []
    params: list = []
    for col, provided, val in (
        ("ns", ns is not None, ns),
        ("key", key is not None, key),
        ("title", title is not None, title),
        ("description", description is not None, description or None),
        ("tags", tags is not None, json.dumps(tags) if tags else None),
        ("data", data is not None, data or None),
    ):
        if provided:
            sets.append(f"{col} = ?")
            params.append(val)
    return sets, params


def update_entry(id, ns, key, title, description, tags, data) -> dict:
    """Patch-update an entry. Raises ValueError for invalid input, EntryNotFound if id
    doesn't exist, EntryDeleted, EntryClash if renaming (ns, key) collides with another entry.
    Returns {'id', 'ns', 'key', 'changed': [col, ...]} plus the keys from _write().
    'changed' lists only columns that get a new value; if none does, nothing is written."""
    if "" in (ns, key, title):
        raise ValueError("ns, key, and title cannot be cleared")
    sets, params = _update_sets(ns, key, title, description, tags, data)
    if not sets:
        raise ValueError("nothing to update — pass at least one field alongside id")
    with get_conn() as conn:
        _lock(conn)
        row = _find_live(conn, id)
        new_ns = ns if ns is not None else row["ns"]
        new_key = key if key is not None else row["key"]
        if (new_ns, new_key) != (row["ns"], row["key"]):
            _raise_if_taken(conn, new_ns, new_key)
        current = conn.execute(
            "SELECT ns, key, title, description, tags, data FROM entries WHERE id = ?", (id,)
        ).fetchone()
        columns = [s.split(" = ")[0] for s in sets]
        changed = [col for col, val in zip(columns, params) if current[col] != val]
        if not changed:
            return {"id": id, "ns": new_ns, "key": new_key, "changed": []}
        # SET clause interpolates only the literal column names from _update_sets(); every
        # caller-supplied value is bound as a parameter. updated_at is set by the
        # entries_au trigger, not here.
        sql = f"UPDATE entries SET {', '.join(sets)} WHERE id = ?"
        effect = _write(conn, id, sql, [*params, id])
    return {"id": id, "ns": new_ns, "key": new_key, "changed": changed, **effect}


def restore_entry(id: int, revision: int | None = None) -> dict:
    """Bring back a deleted entry and/or copy title, description, tags and data of an
    earlier revision into it. ns/key are left alone: they are its current address, and the
    old one may be taken. Raises EntryNotFound, RevisionNotFound, or ValueError if there is
    nothing to do. Returns {'id', 'ns', 'key', 'undeleted'} plus, when a revision was
    copied, the keys from _write()."""
    with get_conn() as conn:
        _lock(conn)
        row = _find(conn, id)
        undeleted = row["deleted_at"] is not None
        result = {"id": id, "ns": row["ns"], "key": row["key"], "undeleted": undeleted}
        oldest, current = _revision_span(conn, id)
        if revision == current and not undeleted:
            raise ValueError(f"revision {revision} is already the current one")
        if revision is None and not undeleted:
            raise ValueError(
                f"id={id} is not deleted — to undo edits: restore(id={id}, revision=N)"
            )
        if revision is not None and revision != current:
            old = conn.execute(
                "SELECT title, description, tags, data FROM entry_revisions "
                "WHERE entry_id = ? AND revision = ?",
                (id, revision),
            ).fetchone()
            if not old:
                raise RevisionNotFound(revision, oldest, current)
            result |= _write(
                conn,
                id,
                "UPDATE entries SET title = ?, description = ?, tags = ?, data = ? WHERE id = ?",
                [old["title"], old["description"], old["tags"], old["data"], id],
            )
        if undeleted:
            conn.execute("UPDATE entries SET deleted_at = NULL WHERE id = ?", (id,))
    return result


def get_entry(id: int, revision: int | None = None) -> dict | None:
    """The entry as it is now, or as it was at `revision`. Besides the columns, returns
    'revision' (the one returned), 'current_revision' and 'oldest_revision'.
    None if the entry doesn't exist; raises RevisionNotFound if the revision doesn't."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT id, ns, key, title, description, tags, data, created_at, updated_at, "
            "deleted_at FROM entries WHERE id = ?",
            (id,),
        ).fetchone()
        if not row:
            return None
        oldest, current = _revision_span(conn, id)
        entry = dict(row)
        if revision is not None and revision != current:
            old = conn.execute(
                "SELECT ns, key, title, description, tags, data, updated_at "
                "FROM entry_revisions WHERE entry_id = ? AND revision = ?",
                (id, revision),
            ).fetchone()
            if not old:
                raise RevisionNotFound(revision, oldest, current)
            entry.update(dict(old))
    entry["revision"] = current if revision is None else revision
    entry["current_revision"] = current
    entry["oldest_revision"] = oldest
    return entry


def _quote_fts_query(query: str) -> str:
    """Quote simple compound words; leave parens, operators, prefix *, column filters and
    existing phrases for FTS5 to interpret as written."""
    return _FTS_COMPOUND.sub(lambda m: m.group(1) or f'"{m.group(2)}"', query)


# Wraps each match in the highlighted copy of `data` that search_entries() returns.
MATCH_START, MATCH_END = "\x02", "\x03"


def search_entries(query: str, ns: str | None, limit: int, offset: int) -> list[sqlite3.Row]:
    """Matches by relevance; deleted entries come after all live ones. Besides the entry,
    returns in_title/in_description/in_tags (did that field match), `marked` (the whole data
    field with MATCH_START/MATCH_END around each match) and `snip`, an excerpt of the first
    of data, description, tags that matched (NULL if only the title did)."""
    params = {
        "query": _quote_fts_query(query),
        "limit": limit,
        "offset": offset,
        "start": MATCH_START,
        "end": MATCH_END,
    }
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT e.id, e.ns, e.key, e.title, e.data, e.updated_at, e.deleted_at,
                   instr(highlight(entries_fts, 0, :start, :end), :start) > 0 AS in_title,
                   instr(highlight(entries_fts, 1, :start, :end), :start) > 0 AS in_description,
                   instr(highlight(entries_fts, 2, :start, :end), :start) > 0 AS in_tags,
                   highlight(entries_fts, 3, :start, :end) AS marked,
                   CASE
                       WHEN instr(highlight(entries_fts, 3, :start, :end), :start) > 0
                           THEN snippet(entries_fts, 3, '**', '**', '...', 20)
                       WHEN instr(highlight(entries_fts, 1, :start, :end), :start) > 0
                           THEN snippet(entries_fts, 1, '**', '**', '...', 20)
                       WHEN instr(highlight(entries_fts, 2, :start, :end), :start) > 0
                           THEN snippet(entries_fts, 2, '**', '**', '...', 20)
                   END AS snip
            FROM entries_fts
            JOIN entries e ON e.id = entries_fts.rowid
            WHERE entries_fts MATCH :query
              AND (:ns IS NULL OR e.ns = :ns OR e.ns LIKE :ns_prefix)
            ORDER BY e.deleted_at IS NOT NULL, bm25(entries_fts) ASC
            LIMIT :limit OFFSET :offset
            """,
            {**params, **_ns_params(ns)},
        ).fetchall()


def count_search_matches(query: str, ns: str | None) -> tuple[int, int]:
    """(live, deleted) number of entries matching a search."""
    with get_conn() as conn:
        total, deleted = conn.execute(
            """
            SELECT COUNT(*), COUNT(e.deleted_at)
            FROM entries_fts
            JOIN entries e ON e.id = entries_fts.rowid
            WHERE entries_fts MATCH :query
              AND (:ns IS NULL OR e.ns = :ns OR e.ns LIKE :ns_prefix)
            """,
            {"query": _quote_fts_query(query), **_ns_params(ns)},
        ).fetchone()
    return total - deleted, deleted


def list_entries(ns: str | None, limit: int, offset: int) -> tuple[list[sqlite3.Row], int]:
    """Most recently updated first; deleted entries come after all live ones."""
    with get_conn() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM entries e "
            "WHERE :ns IS NULL OR e.ns = :ns OR e.ns LIKE :ns_prefix",
            _ns_params(ns),
        ).fetchone()[0]
        rows = conn.execute(
            """
            SELECT e.id, e.ns, e.key, e.title, e.data, e.updated_at, e.deleted_at
            FROM entries e
            WHERE :ns IS NULL OR e.ns = :ns OR e.ns LIKE :ns_prefix
            ORDER BY e.deleted_at IS NOT NULL, e.updated_at DESC
            LIMIT :limit OFFSET :offset
            """,
            {"limit": limit, "offset": offset, **_ns_params(ns)},
        ).fetchall()
    return rows, total


def count_deleted(ns: str | None) -> int:
    with get_conn() as conn:
        return conn.execute(
            "SELECT COUNT(e.deleted_at) FROM entries e "
            "WHERE :ns IS NULL OR e.ns = :ns OR e.ns LIKE :ns_prefix",
            _ns_params(ns),
        ).fetchone()[0]


def list_namespaces() -> list[sqlite3.Row]:
    """Per namespace: live count, deleted count, last update. Namespaces with nothing
    but deleted entries come last."""
    with get_conn() as conn:
        return conn.execute(
            """
            SELECT ns, COUNT(*) - COUNT(deleted_at) AS cnt, COUNT(deleted_at) AS deleted,
                   MAX(updated_at) AS last_updated
            FROM entries
            GROUP BY ns
            ORDER BY COUNT(*) = COUNT(deleted_at), ns
            """
        ).fetchall()


def add_relation(from_id: int, to_id: int, rel: str) -> bool:
    """False if that relation already exists. Raises ValueError for an entry related to
    itself, EntryNotFound (with the first missing id) if either endpoint doesn't exist,
    EntryDeleted if either is deleted."""
    if from_id == to_id:
        raise ValueError("cannot relate an entry to itself")
    with get_conn() as conn:
        for id in sorted({from_id, to_id}):
            _find_live(conn, id)
        cur = conn.execute(
            "INSERT OR IGNORE INTO relations(from_id, to_id, rel) VALUES (?, ?, ?)",
            (from_id, to_id, rel),
        )
        return cur.rowcount > 0


def remove_relation(from_id: int, to_id: int) -> int:
    """Returns the number of relation rows removed (both directions).
    Raises EntryNotFound, or EntryDeleted if either entry is deleted."""
    with get_conn() as conn:
        for id in sorted({from_id, to_id}):
            _find_live(conn, id)
        cur = conn.execute(
            "DELETE FROM relations WHERE (from_id=? AND to_id=?) OR (from_id=? AND to_id=?)",
            (from_id, to_id, to_id, from_id),
        )
        return cur.rowcount


def _relations_rows(id: int, limit: int | None = None) -> list[sqlite3.Row]:
    """Relations touching `id`, most recently added first; those pointing at deleted
    entries come last.

    Ordered by the `relations` table's own rowid, descending — this table has no
    single-column INTEGER PRIMARY KEY (its PK is the composite (from_id, to_id, rel)),
    so SQLite keeps an ordinary hidden rowid that it hands out as max(rowid)+1 on every
    INSERT OR IGNORE. We never delete-and-reinsert a relation, and this codebase never
    runs VACUUM (the only migration that rebuilds a table targets entries_fts, not
    relations), so that rowid stays a reliable proxy for insertion order in practice —
    even though SQLite doesn't document rowid ordering as a general guarantee.
    """
    with get_conn() as conn:
        sql = """
            SELECT r.rel, r.from_id, r.to_id,
                   e.ns, e.key, e.title, e.updated_at, e.deleted_at,
                   CASE WHEN r.from_id = ? THEN 'outgoing' ELSE 'incoming' END AS direction
            FROM relations r
            JOIN entries e ON e.id = CASE WHEN r.from_id = ? THEN r.to_id ELSE r.from_id END
            WHERE r.from_id = ? OR r.to_id = ?
            ORDER BY e.deleted_at IS NOT NULL, r.rowid DESC
        """
        params = [id, id, id, id]
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        return conn.execute(sql, params).fetchall()


def get_relations(id: int) -> list[sqlite3.Row]:
    return _relations_rows(id)


def get_recent_relations(id: int, limit: int) -> tuple[list[sqlite3.Row], int]:
    """Up to `limit` relations for an entry, most recently added first — see _relations_rows
    for what "most recently added" actually means here. Returns (rows, total) where total
    is the full relation count for 'N of M' hints."""
    with get_conn() as conn:
        total = conn.execute(
            "SELECT COUNT(*) FROM relations WHERE from_id = ? OR to_id = ?", (id, id)
        ).fetchone()[0]
    return _relations_rows(id, limit), total


def replace_entry(id: int, old_string: str, new_string: str, replace_all: bool = False) -> dict:
    """Targeted substring replacement within an entry's `data` field.
    Raises EntryNotFound if id doesn't exist, EntryDeleted if it's deleted, ValueError if old_string is empty,
    not found in data, or matches more than once and replace_all is False.
    Returns {'id', 'ns', 'key', 'matches'} plus the keys from _write(); if the replacement
    leaves data as it was, nothing is written and those keys are absent."""
    if not old_string:
        raise ValueError("old_string must not be empty")
    with get_conn() as conn:
        _lock(conn)
        row = _find_live(conn, id)
        data = row["data"] or ""
        count = data.count(old_string)
        if count == 0:
            raise ValueError(
                f"old_string not found in data of id={id} — replace_data edits only data; "
                f"for title, description or tags use save(id={id}, ...)"
            )
        if count > 1 and not replace_all:
            raise ValueError(
                f"old_string matches {count} times in id={id} — pass replace_all=True "
                "or include more surrounding context to match a single occurrence"
            )
        new_data = data.replace(old_string, new_string, -1 if replace_all else 1)
        result = {"id": id, "ns": row["ns"], "key": row["key"], "matches": count}
        if new_data == data:
            return result
        effect = _write(conn, id, "UPDATE entries SET data = ? WHERE id = ?", [new_data, id])
    return {**result, **effect}


def delete_entry(id: int) -> dict:
    """Mark an entry as deleted; its data, history and relations stay until purge_deleted().
    Deleting twice doesn't restart the clock. Raises EntryNotFound.
    Returns {'id', 'ns', 'key', 'deleted_at'}, deleted_at being the earlier date if it
    was already deleted, else None."""
    with get_conn() as conn:
        _lock(conn)
        row = _find(conn, id)
        if not row["deleted_at"]:
            conn.execute(
                "UPDATE entries SET deleted_at = CURRENT_TIMESTAMP WHERE id = ?", (id,)
            )
    return {"id": id, "ns": row["ns"], "key": row["key"], "deleted_at": row["deleted_at"]}


def purge_deleted() -> int:
    """Permanently remove entries deleted more than RETENTION_DAYS ago, along with their
    revisions and relations (cascade). Returns the number of entries removed."""
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM entries WHERE deleted_at < datetime('now', ?)",
            (f"-{RETENTION_DAYS} days",),
        )
        return cur.rowcount
