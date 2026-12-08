"""TrueMed as an MCP server, so any MCP host (Claude Desktop, Gemini CLI, Cursor, ...) can check medicines.

    python -m truemed mcp            # stdio transport

Example host config:
    {"mcpServers": {"truemed": {"command": "python", "args": ["-m", "truemed", "mcp"], "cwd": "/path/to/truemed"}}}
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from . import tools

server = MCPServer(
    name="truemed",
    instructions=("Checks Indian medicine brands against CDSCO banned combinations, Jan Aushadhi generics and "
                  "NPPA ceiling prices, from one Relate graph. Call search_brands first, then check_medicine. "
                  "Quote the notification numbers and drug codes the tools return. Not medical advice."),
)

for fn in tools.TOOLS:
    server.add_tool(fn)


def main():
    server.run("stdio")


if __name__ == "__main__":
    main()
