"""Lines and markdown outline of an entry's `data`, for reading large entries in parts."""

import re

# Data longer than this is outlined by get() instead of returned whole.
FULL_DATA_LIMIT = 5000
# Deeper heading levels are dropped from a longer table of contents.
TOC_MAX_ITEMS = 40
# How much of data without headings is shown in place of a table of contents.
PREVIEW_LINES = 10
PREVIEW_CHARS = 1000

_HEADING = re.compile(r"(#{1,6}) +\S")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_RANGE = re.compile(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?")


def split_lines(data: str) -> list[str]:
    """Lines as search and get number them: split on newlines only, the final one ignored."""
    return data.removesuffix("\n").split("\n")


def parse_range(lines: str, total: int) -> tuple[int, int]:
    """(first, last) line numbers for "from-to" or "N"; an end past the data is clipped.
    Raises ValueError."""
    match = _RANGE.fullmatch(lines)
    if not match:
        raise ValueError(f'lines must be "from-to", "N" or "all", got {lines!r}')
    first = int(match[1])
    last = int(match[2] or match[1])
    if not 1 <= first <= last:
        raise ValueError(f"invalid line range {lines!r}")
    if first > total:
        raise ValueError(f"line {first} is past the end, data has {total} lines")
    return first, min(last, total)


def _headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(line number, level, text) of each heading outside fenced code blocks."""
    found = []
    fence = ""
    for number, line in enumerate(lines, start=1):
        marker = _FENCE.match(line)
        if fence:
            # Closed by a bare run of the same character, at least as long.
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
        elif marker:
            fence = marker[1]
        elif heading := _HEADING.match(line):
            found.append((number, len(heading[1]), line.rstrip()))
    return found


def _sections(lines: list[str]) -> list[tuple[int, int, int, str]]:
    """(first, last, level, heading) per section; a section includes its subsections."""
    headings = _headings(lines)
    sections = []
    for i, (first, level, text) in enumerate(headings):
        following = (n for n, other, _ in headings[i + 1:] if other <= level)
        sections.append((first, next(following, len(lines) + 1) - 1, level, text))
    return sections


def outline(data: str) -> str:
    """Table of contents with line ranges, or the first lines if there are no headings."""
    lines = split_lines(data)
    sections = _sections(lines)
    if not sections:
        preview = "\n".join(lines[:PREVIEW_LINES])
        if len(preview) > PREVIEW_CHARS:
            preview = preview[:PREVIEW_CHARS] + "..."
        return f"no headings; first lines:\n{preview}"

    top = min(level for _, _, level, _ in sections)
    shown = sections
    deepest = max(level for _, _, level, _ in shown)
    while len(shown) > TOC_MAX_ITEMS and deepest > top:
        deepest -= 1
        shown = [s for s in sections if s[2] <= deepest]

    out = ["contents:"]
    first_heading = sections[0][0]
    if any(line.strip() for line in lines[:first_heading - 1]):
        out.append(f"  1-{first_heading - 1}  (before the first heading)")
    out += [
        f"  {'  ' * (level - top)}{first}-{last}  {text}"
        for first, last, level, text in shown[:TOC_MAX_ITEMS]
    ]
    if len(shown) > TOC_MAX_ITEMS:
        out.append(f"  (+{len(shown) - TOC_MAX_ITEMS} more sections)")
    return "\n".join(out)
