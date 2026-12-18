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
