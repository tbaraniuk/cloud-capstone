"""MCP server over stdio: four tools over the coordinator HTTP API (ADR-0010)."""

import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

COORDINATOR_URL = os.environ.get("COORDINATOR_URL", "http://127.0.0.1:8000")

mcp = MCPServer("capstone-store")
client = httpx.AsyncClient(base_url=COORDINATOR_URL, trust_env=False, timeout=10)


async def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    """One request to the coordinator. Any failure becomes a tool error for the agent."""
    try:
        response = await client.post(path, json=body)
    except httpx.TransportError:
        raise ToolError(f"the coordinator at {COORDINATOR_URL} is unreachable")
    if response.status_code >= 400:
        raise ToolError(f"{response.status_code}: {response.text}")
    return response.json()


@mcp.tool()
async def exists(table: str, key: dict[str, Any]) -> dict[str, Any]:
    """Check whether a record with this key is present. `key` holds the key attributes of the table."""
    return await post("/exists", {"table": table, "key": key})


@mcp.tool()
async def create(table: str, record: dict[str, Any]) -> dict[str, Any]:
    """Store a record, replacing the one with the same key. `record` must contain the key attributes of the table."""
    return await post("/create", {"table": table, "record": record})


@mcp.tool()
async def read(table: str, key: dict[str, Any]) -> dict[str, Any]:
    """Read the record with this key. Fails with "404" if there is none."""
    return await post("/read", {"table": table, "key": key})


@mcp.tool()
async def delete(table: str, key: dict[str, Any]) -> dict[str, Any]:
    """Delete the record with this key."""
    return await post("/delete", {"table": table, "key": key})


if __name__ == "__main__":
    mcp.run()
