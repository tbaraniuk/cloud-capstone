"""MCP server: six tools over the coordinator HTTP API. Stdio by default, streamable HTTP with MCP_TRANSPORT=http."""

import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

COORDINATOR_URL = os.environ.get("COORDINATOR_URL", "http://127.0.0.1:8000")

# One JSON body per call and no session, so any task of the service can serve any call.
HTTP_OPTIONS: dict[str, Any] = {"json_response": True, "stateless_http": True}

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


@mcp.tool()
async def create_table(
    name: str, partition_key: str, sort_key: str | None = None
) -> dict[str, Any]:
    """Define a table. It can not be changed or removed afterwards, so check `list_tables` first."""
    return await post(
        "/create-table", {"name": name, "partition_key": partition_key, "sort_key": sort_key}
    )


@mcp.tool()
async def list_tables() -> dict[str, Any]:
    """List the tables with their partition key and sort key."""
    return await post("/list-tables", {})


if __name__ == "__main__":
    if os.environ.get("MCP_TRANSPORT") == "http":
        mcp.run("streamable-http", host="0.0.0.0", port=8000, **HTTP_OPTIONS)
    else:
        mcp.run()
