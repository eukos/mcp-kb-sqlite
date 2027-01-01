from mcp_kb_sqlite.app import mcp
from mcp_kb_sqlite.db import init_db, queries
from mcp_kb_sqlite.tools.delete import delete
from mcp_kb_sqlite.tools.get import get
from mcp_kb_sqlite.tools.list import list, list_namespaces
from mcp_kb_sqlite.tools.relations import get_relations, relate
from mcp_kb_sqlite.tools.replace_data import replace_data
from mcp_kb_sqlite.tools.restore import restore
from mcp_kb_sqlite.tools.save import save
from mcp_kb_sqlite.tools.search import search

__all__ = [
    'delete', 'get', 'get_relations', 'list', 'list_namespaces', 'relate', 'replace_data', 'restore',
    'save', 'search',
]


def main() -> None:
    init_db()
    queries.purge_deleted()
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
