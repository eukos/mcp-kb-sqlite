# Changelog

## 0.3.0

Bad edits and deletions can now be undone, and large entries can be read in parts.

### Breaking changes

- `replace` is renamed to `replace_data`. Update permission allow-lists and installed skills.
- `get` no longer takes `include_data`: it returns `data` by default.
- `delete` no longer removes the entry right away: it marks it as deleted. The entry stays visible,
  can't be edited or linked, and keeps its `ns` + `key` taken. It is removed for good after 30 days.
- Replies of all tools have a new format. Anything that parses them needs an update.

### Upgrading

The database schema is upgraded when the server starts, after a copy of the database is saved next to
it as `kb.db.bak-<timestamp>`. Restart every client that shares the database: an older server on an
upgraded database still records revisions, but its `delete` removes the entry with its history, and it
shows deleted entries as live.

If you installed the `/kb-use` and `/kb-update` skills as copies, copy them again from `skills/`.

### Added

- Revisions: every edit keeps the previous state of the entry, the last 100 per entry.
  `get(id, revision=N)` reads one. (#10)
- `restore(id, revision=None)` brings back a deleted entry or an earlier revision. (#10)
- `get(id, lines="from-to")` reads part of `data`. Data over 5000 characters comes as a table of
  contents unless you ask for `lines`. (#11)
- `search` shows the size of `data` and the numbers of the matching lines, and takes the snippet from
  the field that matched. (#11)

### Changed

- Write replies report how the size of `data` changed and the `restore` call that undoes the write.
  A write that changes nothing says so.
- `relate` rejects linking an entry to itself, and says when the relation already exists.

### Fixed

- Two concurrent `save` calls creating the same `ns` + `key` no longer fail with `IntegrityError`.
- A negative `limit` in `search` or `list` no longer returns every entry.
- A failed or concurrent schema upgrade can't leave the database half-migrated.

### Security

- `opentelemetry-api` is upgraded in the lockfile (Dependabot alerts #29, #30).

Earlier releases: see the git tags.
