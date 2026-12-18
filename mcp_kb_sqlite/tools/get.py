import json

from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import queries
from mcp_kb_sqlite.tools._format import RECENT_RELATION_LIMIT, fmt_date, relation_lines


@mcp.tool()
def get(id: int, include_data: bool = False) -> str:
    """Fetch a KB entry by id. Returns title, description, tags, and dates by default;
    pass include_data=True to also get the data payload. Also lists related entries."""
    row = queries.get_entry(id)
    if not row:
        return f"Not found: id={id}"
    tags = json.loads(row["tags"]) if row["tags"] else []
    tags_str = f"  tags={tags}" if tags else ""
    desc_str = f"\n{row['description']}" if row["description"] else ""
    out = (
        f"id={row['id']} | {row['ns']}/{row['key']}{tags_str}"
        f"  created: {fmt_date(row['created_at'])}  updated: {fmt_date(row['updated_at'])}\n"
        f"{row['title']}{desc_str}"
    )
    rels, total = queries.get_recent_relations(id, RECENT_RELATION_LIMIT)
    if rels:
        if total > len(rels):
            out += f"\nrelations (last {len(rels)} of {total} — call get_relations for all):"
        else:
            out += f"\nrelations ({total}):"
        out += "\n" + relation_lines(rels)
    if include_data and row["data"]:
        out += f"\n\n--- data ---\n{row['data']}"
    return out
