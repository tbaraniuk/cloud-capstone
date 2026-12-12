## Context

See proposal.md - Why. The coordinator already has `/create`, `/read`,
`/exists`, and `/delete` (ADR-0005: one POST per operation, JSON). It answers
404 for an unknown table or a missing record, 400 for a bad body, and 503 when
the shards can not answer. Tables are made with `/create-table`, not by the
agent.

## Goals / Non-Goals

**Goals:** an MCP client can use the four operations, and the agent limits
are written down in one ADR.

**Non-Goals:** authorization, a network transport, defence against prompt
injection, changes to the coordinator, tools for cluster operations.

## Decisions

- **stdio transport.** The client starts the process, so there is no port and
  no token. *Alternative:* streamable HTTP as a service on AWS, which allows
  a token and use from n8n but needs deployment and an authorization scheme.
- **A separate process over the coordinator HTTP API.** The coordinator stays
  as it is, and the MCP process can only do what the HTTP API allows.
  *Alternative:* mount MCP inside the coordinator, which has fewer processes
  but puts agent access into the coordinator itself.
- **Official `mcp` Python SDK.** It builds the tool list and the input schemas
  from typed Python functions, and its tool error type returns an error result
  to the agent. *Alternative:* implement JSON-RPC by hand, which is more code
  to explain for no gain.
- **One module, `src/capstone/mcp_server.py`.** One tool per function, each
  does one `httpx` POST to the coordinator. The coordinator address comes from
  an environment variable.
- **Errors.** A coordinator status 4xx or 5xx, or a transport error, becomes a
  tool error with the coordinator message in it. Not found on `read` is an
  error too, because the coordinator answers 404.
- **Boundaries of the agent (the ADR).** The agent may create, read, check,
  and delete records. It may not create tables or change the cluster. There
  is no authorization: stdio gives access to whoever starts the process.
  Data is trusted, so prompt injection through a stored value is accepted.

## Risks / Trade-offs

- [The agent can delete any record] → accepted for the lab, written in the
  ADR. A read-only switch can be added later.
- [A value read by the agent can contain instructions for it] → accepted, the
  data is trusted. The ADR names it, because it is a control question of M4.
- [No authorization on stdio] → the process runs on the machine of the user,
  so the user is the only caller. This does not hold if the same server is
  later served over the network.
