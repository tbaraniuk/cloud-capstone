# ADR-0010: Boundaries of the agent in the MCP server

- **Milestone:** M4 — Monitoring and handling failures

## Glossary

- **MCP (Model Context Protocol):** a protocol with which an AI agent finds
  and calls the tools of a server.
- **Prompt injection:** text in the data that the agent reads and takes for an
  instruction.

## Context

The store is opened to AI agents through an MCP server. We must decide which
operations the agent gets, who may use them, and whether we defend against
instructions hidden in stored values.

## Decision

- **Tools:** option 1 (the four record operations). The agent can not create
  tables or change the cluster.
- **Authorization:** option 1 (none). The MCP server runs over stdio, so
  whoever starts the process can use all four tools, including `delete`.
- **Stored values:** option 1 (trusted).

We choose the simplest set for the lab. The risks are listed in Consequences.

## Consequences

- The agent can delete any record in any table.
- A stored value can contain text that the agent obeys. Nothing stops it.
- If the server is later served over the network, authorization must be added
  first. Stdio gives it for free only because the caller is the user.

## Considered options

### Which tools does the agent get

1. `exists`, `create`, `read`, `delete`.
2. Option 1 plus `create-table`.
3. Option 2 plus `register-shard` and `join-shard`.
4. Option 1 without `delete` (read and write only).

**Option 1.** These are the operations the milestone asks for.

**Option 2** lets the agent define tables. A wrong table definition can not be
changed by the agent afterwards, because the API has no way to change it.

**Option 3** lets the agent change which shards take traffic. A wrong call
can break the cluster.

**Option 4** removes the worst action, but the milestone asks for `delete`.

### How the agent is authorized

1. None. Stdio, the caller is whoever started the process.
2. A static token. The server runs over HTTP and checks it.
3. Per-tool or per-table permissions, for example a read-only mode.

**Option 1** is free, and it fits as long as the server runs on the machine of
the user.

**Option 2** needs the server to run over the network, and a way to store and
hand out the token.

**Option 3** is the only one that limits what an authorized agent does. It
needs a permission model that we do not have.

### Stored values

1. Trusted.
2. Marked as data in the tool description, and limited in size.
3. Not given to the agent without a check, for example a filter for
   instruction-like text.

**Option 1** is allowed because we write the data ourselves, and no one else
writes into the store.

**Option 2** helps against some mistakes of the model. It does not stop an
instruction written in a value.

**Option 3** needs a reliable check, and no simple one exists.
