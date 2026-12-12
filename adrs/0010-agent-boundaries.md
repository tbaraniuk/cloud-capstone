# ADR-0010: Boundaries of the agent in the MCP server

- **Milestone:** M4 — Monitoring and handling failures
- **Replaced in part:** how users reach the store is decided in [ADR-0016](0016-user-access.md)

## Glossary

- **MCP (Model Context Protocol):** a protocol with which an AI agent finds
  and calls the tools of a server.
- **Agent:** a language model in a loop that can call tools. It works in four
  steps:
  1. The client (here Claude Code) gives the model the goal of the user and
     the list of tools. The list comes from the MCP server: the name, the
     description, and the schema of the parameters of each tool.
  2. The model answers with a tool call, for example
     `read(table="users", key={"id": 1})`. The model does not touch the store.
  3. The client runs the call through the MCP server, which sends a request
     to the coordinator.
  4. The result goes back into the context of the model as text. The model
     calls another tool or answers the user.

  So the agent can do only what the tool list allows, and the client can ask
  the human before a call. Every stored value that the agent reads enters its
  context as text.
- **Prompt injection:** text in the data that the agent reads and takes for an
  instruction.

## Context

The store is opened to AI agents through an MCP server. We must decide which
operations the agent gets, what it may do, and whether we defend against
instructions hidden in stored values. Who can reach the store is in
[ADR-0016](0016-user-access.md).

## Decision

- **Tools:** the four record operations (`exists`, `create`, `read`,
  `delete`), plus `create_table` and `list_tables`. The agent can not change
  the cluster.
- **What the agent may do:** the client asks the human before the agent calls
  `delete` or `create_table`. The other calls run without a question.
- **Stored values:** trusted. The agent receives them unchanged. Nothing marks
  them as data or filters text that looks like an instruction.

The risks are listed in Consequences.

## Consequences

- The agent can delete any record in any table, if the human agrees.
- `create` overwrites a record with the same key, and the human is not asked.
- A stored value can contain text that the agent obeys. Nothing stops it.
- Any user with a valid login can use all six tools (ADR-0016).
- This agent can not change the cluster. If a stored value fools it, the harm
  stays inside the records and the tables.
- `list_tables` needs its own endpoint (`/list-tables`) in the coordinator.

## Considered options

### Which tools does the agent get

| # | Tools | What the agent can do | Risk |
|---|-------|-----------------------|------|
| 1 | `exists`, `create`, `read`, `delete` | Work with records only | A wrong `delete` loses a record |
| 2 | Option 1 + `create_table`, `list_tables` | Also define tables and see the list of tables | A wrong table definition stays: the API can not change it |
| 3 | Option 2 + `register-shard`, `join-shard` | Also change which shards take traffic | A wrong call can break the cluster |
| 4 | `exists`, `create`, `read` | Read and write records, no `delete` | The agent can not undo its own wrong `create` |
| 5 | Option 1 + `create-shard`, `scale` (start or stop ECS services) | Also grow or shrink the cluster | The MCP process needs AWS rights over the infrastructure. An instruction hidden in a value that the agent reads can reach the cluster |

**Chosen: option 2.** The agent touches records and tables, never the cluster.
Changes to the cluster belong to the ops agent, which runs as a separate
process with its own rights and its own boundary (the M5 ADR on the limits of
the ops agent).

### What the agent may do once connected

| # | How | Where it works | Limit |
|---|-----|----------------|-------|
| 1 | No restriction | - | The agent can delete any record in any table |
| 2 | Read-only mode: an environment variable removes `create` and `delete` from the tool list | MCP process | Set by whoever starts the process |
| 3 | The client asks the human before the agent calls `delete` or `create_table` | Claude Code | A setting of the client, not our code. The MCP hint `destructiveHint` is only a recommendation |
| 4 | Allowlist of tables | MCP process | Needs a config that someone maintains |

**Chosen: option 3.** These two calls can not be undone: a deleted record is
lost, and a table definition can not be changed. A person confirms them, so a
wrong call can be stopped before it runs. `create` replaces a record with the
same key and runs without a question.

### Stored values

| # | Handling | Protects against | Gap |
|---|----------|------------------|-----|
| 1 | Trusted | Nothing | An instruction written in a value is obeyed |
| 2 | Marked as data in the tool description, and limited in size | Some mistakes of the model | Does not stop an instruction written in a value |
| 3 | Not given to the agent without a check, for example a filter for instruction-like text | Instructions in values | Needs a reliable check, and no simple one exists |

**Chosen: option 1.** We write the data ourselves, and no one else writes
into the store.
