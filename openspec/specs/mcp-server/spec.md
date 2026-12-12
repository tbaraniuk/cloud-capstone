# mcp-server Specification

## Purpose

Lets an AI agent use the store through MCP with six tools, and fixes what the
agent can not do.

## Requirements

### Requirement: Six tools
The MCP server SHALL speak MCP over stdio and expose exactly six tools:
`exists`, `create`, `read`, `delete`, `create_table`, and `list_tables`. Each
tool SHALL have a description and a JSON Schema for its input. `exists`,
`read`, and `delete` take a table name and a key. `create` takes a table name
and a record. `create_table` takes a table name, a partition key, and an
optional sort key. `list_tables` takes nothing and returns the tables with
their keys. The key and the record have the same shape as in the coordinator
API.

#### Scenario: Tool list
- **WHEN** the client asks for the list of tools
- **THEN** it gets `exists`, `create`, `read`, `delete`, `create_table`, and `list_tables`, each with a description and an input schema, and no other tool

#### Scenario: Invalid arguments
- **WHEN** the client calls a tool without a required argument
- **THEN** the call is rejected against the schema and no request reaches the coordinator

### Requirement: Tools use the coordinator
Each tool SHALL send one request to the matching coordinator endpoint and
SHALL return the answer of the coordinator. The MCP server SHALL NOT keep
records or route requests itself.

#### Scenario: Create then read
- **WHEN** the agent calls `create` for a record and then `read` for its key
- **THEN** `read` returns that record

#### Scenario: Exists
- **WHEN** the agent calls `exists` for a key
- **THEN** the result tells whether a record with that key is present

#### Scenario: Delete
- **WHEN** the agent calls `delete` for a key and then `exists` for the same key
- **THEN** `exists` reports that the record is not present

### Requirement: Errors reach the agent
When the coordinator answers with an error, or does not answer, the tool
SHALL return an error result with a message that tells the agent what
failed. The MCP server SHALL NOT stop.

#### Scenario: Record not found
- **WHEN** the agent calls `read` for a key that is not present
- **THEN** the result is an error that says the record was not found

#### Scenario: Unknown table
- **WHEN** the agent calls a tool for a table that does not exist
- **THEN** the result is an error that says the table is unknown

#### Scenario: Coordinator is down
- **WHEN** the coordinator does not answer
- **THEN** the result is an error that says the coordinator is unreachable, and the next call is served normally

### Requirement: Cluster operations are not exposed
The MCP server SHALL NOT expose registering a shard or joining a shard.

#### Scenario: No cluster tools
- **WHEN** the client asks for the list of tools
- **THEN** there is no tool for `register-shard` or `join-shard`

### Requirement: No authorization of its own
The MCP server SHALL NOT check who calls it. Anyone who starts the process
can use all six tools, including `delete`, on all tables. The values of the
records are passed to the agent as they are.

#### Scenario: Delete is allowed
- **WHEN** the agent calls `delete` for an existing key
- **THEN** the record is deleted
