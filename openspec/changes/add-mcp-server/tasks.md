## 1. ADR

- [x] 1.1 Write the ADR of the agent boundaries (tools, what is not exposed, no authorization, trusted data); verify it is in `adrs/` and agrees with design.md

## 2. Server

- [x] 2.1 Add the `mcp` SDK dependency and verify `uv sync` succeeds
- [x] 2.2 Implement the four tools in `src/capstone/mcp_server.py` over the coordinator HTTP API; verify tests with a fake coordinator: each tool sends one request and returns its answer, and the tool list has no other tools
- [x] 2.3 Map coordinator errors and an unreachable coordinator to tool errors; verify tests for not found, unknown table, 503, and a coordinator that is down followed by a normal call

## 3. Verify

- [ ] 3.1 Connect an MCP client (Claude or Q CLI) to the running server; verify create, read, exists, and delete work and an error is shown to the agent
- [x] 3.2 Update `README.md`: how to start the server and connect a client; verify by following it
