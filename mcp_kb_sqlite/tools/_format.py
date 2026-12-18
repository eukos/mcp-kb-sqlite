"""Text formatting shared by the tools."""


def fmt_date(ts: str | None) -> str:
    return ts[:10] if ts else "?"


RECENT_RELATION_LIMIT = 10


def relation_lines(rows) -> str:
    lines = []
    for r in rows:
        arrow = "-->" if r["direction"] == "outgoing" else "<--"
        other_id = r["to_id"] if r["direction"] == "outgoing" else r["from_id"]
        lines.append(
            f"  [{r['rel']}] {arrow} id={other_id} | {r['ns']}/{r['key']} — {r['title']}"
            f"  (updated: {fmt_date(r['updated_at'])})"
        )
    return "\n".join(lines)


def change_note(result: dict, data_changed: bool = True) -> str:
    """Tail of a write reply, so a destructive edit is visible and easy to undo."""
    saved = result.get("saved_revision")
    if saved is None:
        return ""
    sizes = (
        f"data: {result['data_before']} → {result['data_after']} chars, "
        if data_changed
        else ""
    )
    return f"; {sizes}previous saved as revision {saved}"
