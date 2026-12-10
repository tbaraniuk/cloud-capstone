# ADR-0010: Boundaries of the agent in the MCP server

- **Milestone:** M4 — Monitoring and handling failures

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
- **SSM (AWS Systems Manager):** the AWS service whose Session Manager opens
  a tunnel to a machine without an open port. Access is checked by IAM.
- **SSM tunnel:** a port forwarding session of SSM Session Manager. It works
  in three steps:
  1. The SSM agent on a helper EC2 in the private subnet opens an outbound
     connection to the SSM service. Nothing connects in to the EC2.
  2. On the machine of the user, `aws ssm start-session` asks the SSM service
     for a session. IAM checks the permission `ssm:StartSession`.
  3. The machine of the user opens a local port, for example 8000. A request
     to this port goes to the SSM service, then to the SSM agent, which
     connects to the coordinator by its private address and port. The
     response goes back the same way.
- **Prompt injection:** text in the data that the agent reads and takes for an
  instruction.

## Context

The store is opened to AI agents through an MCP server. We must decide which
operations the agent gets, who may use them, and whether we defend against
instructions hidden in stored values.

## Decision

- **Tools:** the four record operations (`exists`, `create`, `read`,
  `delete`), plus `create-table` and `list-tables`. The agent can not change
  the cluster.
- **Reaching the store:** an SSM tunnel. The MCP server runs over stdio on the
  machine of the user. The coordinator stays in the private subnet, and no
  port is opened.
- **What the agent may do:** the client asks the human before the agent calls
  `delete` or `create-table`. The other calls run without a question.
- **Stored values:** trusted. The agent receives them unchanged. Nothing marks
  them as data or filters text that looks like an instruction.

The risks are listed in Consequences.

## Consequences

- The agent can delete any record in any table, if the human agrees.
- `create` overwrites a record with the same key, and the human is not asked.
- A stored value can contain text that the agent obeys. Nothing stops it.
- Whoever has the IAM permission for the SSM tunnel reaches the coordinator
  with every operation of its API, not only the tools of the MCP server.
- This agent can not change the cluster. If a stored value fools it, the harm
  stays inside the records and the tables.
- `list-tables` needs a new endpoint in the coordinator, which has none.
- If the MCP server is later served over the network (public HTTPS with a
  token), a token check must be added first.

## Considered options

### Which tools does the agent get

| # | Tools | What the agent can do | Risk |
|---|-------|-----------------------|------|
| 1 | `exists`, `create`, `read`, `delete` | Work with records only | A wrong `delete` loses a record |
| 2 | Option 1 + `create-table`, `list-tables` | Also define tables and see the list of tables | A wrong table definition stays: the API can not change it |
| 3 | Option 2 + `register-shard`, `join-shard` | Also change which shards take traffic | A wrong call can break the cluster |
| 4 | `exists`, `create`, `read` | Read and write records, no `delete` | The agent can not undo its own wrong `create` |
| 5 | Option 1 + `create-shard`, `scale` (start or stop ECS services) | Also grow or shrink the cluster | The MCP process needs AWS rights over the infrastructure. An instruction hidden in a value that the agent reads can reach the cluster |

**Chosen: option 2.** The agent touches records and tables, never the cluster.
Changes to the cluster belong to the ops agent, which runs as a separate
process with its own rights and its own boundary (the M5 ADR on the limits of
the ops agent).

### Who can reach the store

| # | How | Requires | Limits |
|---|-----|----------|--------|
| 1 | Local only. The MCP server and the coordinator run on the machine of the user | Nothing | The store in AWS is not reachable |
| 2 | SSM tunnel. The MCP server runs over stdio on the machine of the user, and a tunnel leads to the coordinator in the private subnet | An IAM user or role with `ssm:StartSession`, and a small EC2 with the SSM agent in the private subnet | Who can open the tunnel, not what the agent does. No open port |
| 3 | Public HTTPS with a token. The MCP server runs in AWS behind an ALB (Application Load Balancer) | Public subnets in two zones, a domain and a certificate, a token check in the MCP server | Who can connect, not what the agent does. Open port |

**Chosen: option 2.** The only client is Claude Code on the machine of the
user, so no inbound port is needed.

### What the agent may do once connected

| # | How | Where it works | Limit |
|---|-----|----------------|-------|
| 1 | No restriction | - | The agent can delete any record in any table |
| 2 | Read-only mode: an environment variable removes `create` and `delete` from the tool list | MCP process | Set by whoever starts the process |
| 3 | The client asks the human before the agent calls `delete` or `create-table` | Claude Code | A setting of the client, not our code. The MCP hint `destructiveHint` is only a recommendation |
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
