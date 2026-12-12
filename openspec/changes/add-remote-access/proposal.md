## Why

Today the store can be used only from a machine that has an AWS identity, the
Session Manager plugin, and a manually started client task (ADR-0010, SSM
tunnel). Users must work through the API and through MCP (Model Context
Protocol) from any machine, with their own login.

## What Changes

- A new API Gateway HTTP API is the only public entrance. It exposes the
  record and table endpoints of the coordinator (`/create`, `/read`,
  `/exists`, `/delete`, `/create-table`, `/list-tables`) and `/mcp`. It does
  not expose `register-shard`, `join-shard`, or the health endpoints.
- The gateway reaches the coordinator and the MCP server through a VPC link
  V2 and AWS Cloud Map. The coordinator and the MCP server are registered in
  Cloud Map with SRV records, because the gateway needs the port. The
  coordinator keeps its A record, because the shards and the benchmark use it.
- A Cognito user pool issues JWTs (JSON Web Tokens). A JWT authorizer on the
  gateway rejects requests without a valid token.
- The MCP server runs as an ECS service and speaks streamable HTTP
  (`json_response`, `stateless_http`) on `/mcp`, next to the existing stdio
  mode. It calls the coordinator by its private address.
- **BREAKING:** the SSM tunnel and the client task stop being the way to
  reach the store. ADR-0010 is replaced by a new ADR.

## Capabilities

### New Capabilities

- `remote-access`: the gateway, its routes, the login with Cognito, and what
  the gateway refuses.

### Modified Capabilities

- `mcp-server`: a second transport (streamable HTTP) for the ECS service.
  The statement that the server has no authorization of its own changes:
  the HTTP transport accepts only calls that come through the gateway.

## Impact

- Code: `src/capstone/mcp_server.py` (transport choice by an environment
  variable), a container image for the MCP server, and tests.
- Infrastructure: new templates for the gateway, VPC link, Cognito, and the
  MCP ECS service; the coordinator's Cloud Map service gets SRV records next
  to its A record.
- Docs: a new ADR that replaces ADR-0010 on how users reach the store,
  `README.md`, `docs/McpAws.md`, and `docs/defense/M4.md`.
- Cost: the gateway and Cognito are billed per request; the MCP service is
  one more Fargate task.
