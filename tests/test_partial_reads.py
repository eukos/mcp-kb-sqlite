from datetime import datetime, timezone

import pytest

import mcp_kb_sqlite.db as db_module
from mcp_kb_sqlite.db import init_db
from mcp_kb_sqlite.server import delete, get, save, search
from mcp_kb_sqlite.tools._outline import FULL_DATA_LIMIT, outline

TODAY = datetime.now(timezone.utc).date().isoformat()

FILLER = "x" * FULL_DATA_LIMIT
DOC = f"""intro
# Top
```bash
# a comment, not a heading
```
## Child
needle {FILLER}
# Next
tail
"""


@pytest.fixture(autouse=True)
def temp_db(monkeypatch, tmp_path):
    monkeypatch.setattr(db_module, "_db_path", None)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "kb.db"))
    init_db()


def _entry(data):
    save(ns="proj", key="a", title="Title", data=data)


def test_large_entry_comes_as_table_of_contents():
    _entry(DOC)
    result = get(1)
    assert FILLER not in result
    assert f"data: 9 lines, {len(DOC)} chars" in result
    assert result.endswith(
        "contents:\n  1-1  (before the first heading)\n  2-7  # Top\n    6-7  ## Child\n  8-9  # Next"
    )


@pytest.mark.parametrize("size, whole", [(FULL_DATA_LIMIT, True), (FULL_DATA_LIMIT + 1, False)])
def test_full_data_limit(size, whole):
    _entry("y" * size)
    assert get(1).endswith("y" * size) is whole


def test_lines_all_returns_everything():
    _entry(DOC)
    assert get(1, lines="all").endswith(f"--- data ---\n{DOC}")


@pytest.mark.parametrize("lines, span, body", [
    ("8-9", "8-9", "# Next\ntail"),
    ("2", "2-2", "# Top"),
    ("8-500", "8-9", "# Next\ntail"),
])
def test_lines_returns_that_range_verbatim(lines, span, body):
    _entry(DOC)
    assert get(1, lines=lines) == (
        f"id=1 | proj/a | updated {TODAY} | data: 9 lines, {len(DOC)} chars\n"
        f"  title: Title\n  revision: 1, showing lines {span} of 9\n\n--- data ---\n{body}"
    )


@pytest.mark.parametrize("lines", ["0-3", "5-2", "10", "abc", ""])
def test_bad_range_is_an_error(lines):
    _entry(DOC)
    assert get(1, lines=lines).startswith("Error: ")


def test_lines_of_entry_without_data():
    _entry(None)
    assert get(1, lines="1") == "Error: id=1 has no data"


def test_lines_of_old_revision_and_deleted_entry():
    _entry("one\ntwo")
    save(id=1, data="changed")
    delete(1)
    result = get(1, lines="2", revision=1)
    assert "| [DELETED " in result.split("\n")[0]
    assert "revision: 1 (OLD, current: 2), showing lines 2-2 of 2" in result
    assert result.endswith("--- data ---\ntwo")


def test_line_numbers_from_search_address_the_same_line_in_get():
    _entry("a\r\nb\x0cc\u2028d\nneedle here\n")
    assert "data (line 3)" in search("needle")
    assert get(1, lines="3").endswith("--- data ---\nneedle here")


def test_outline_without_headings_shows_capped_preview():
    result = outline("z" * 9000)
    assert result.startswith("no headings; first lines:\nzzz")
    assert len(result) < 1100


def test_outline_trims_deepest_levels_then_cuts():
    deep = outline("# A\n" + "## B\n" * 50)
    assert deep == "contents:\n  1-51  # A"
    flat = outline("# A\n" * 45)
    assert flat.endswith("(+5 more sections)")


def test_outline_tilde_fence_is_not_closed_by_backticks():
    assert "# hidden" not in outline("~~~\n```\n# hidden\n~~~\n# shown")
