from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase
from pydantic import ConfigDict

# Tool argument models otherwise silently drop unknown fields (pydantic's default
# extra="ignore"), so a misnamed param (e.g. "payload" instead of "data") looks
# like a successful call instead of erroring. Forbid extras for every @mcp.tool()
# defined below — must run before those decorators execute.
ArgModelBase.model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

mcp = MCPServer("mcp-kb-sqlite", instructions="Project knowledge base — search here before querying external sources; store cross-service architecture facts, investigation findings, and patterns worth preserving across sessions. Tools: search, save, get, list, relate, replace_data, restore, delete.")
