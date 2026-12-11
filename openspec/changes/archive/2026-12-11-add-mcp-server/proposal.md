## Why

M4 part 3 requires that AI agents can use the store through an MCP (Model
Context Protocol) server, with EXISTS, CREATE, READ, and DELETE as tools, and
that the limits of what an agent may do are documented.

## What Changes

- A new process, the MCP server, speaks MCP over stdio. The MCP client
  (Claude, Q CLI) starts it as a child process.
- The server exposes four tools: `exists`, `create`, `read`, `delete`. Each
  tool calls the matching coordinator endpoint over HTTP.
- The server does not expose `create-table`, `register-shard`, or
  `join-shard`.
- The server has no authorization of its own. Whoever starts the process may
  use all four tools. The data in the store is trusted, so prompt injection
  through stored values is accepted, not defended against.
- The coordinator does not change.
- A new ADR records the limits of the agent (mandatory ADR of M4).

## Capabilities

### New Capabilities

- `mcp-server`: the tools of the server, their schemas, and their errors.

### Modified Capabilities

None.

## Impact

- Code: a new module `mcp_server.py` under `src/capstone/` and its tests.
- Dependencies: the `mcp` Python SDK.
- Docs: a new ADR for the agent boundaries, and the README (how to start the
  server and verify it with an MCP client).
- Infrastructure: none. The server runs on the machine of the client and
  reaches the coordinator by its address.
