## ADDED Requirements

### Requirement: Streamable HTTP transport
The MCP server SHALL be able to speak MCP over streamable HTTP on `/mcp`, in
addition to stdio. In this mode it SHALL answer every call with one JSON body
and SHALL keep no session between calls, so several copies of the server can
serve the same client.

#### Scenario: Call through HTTP
- **WHEN** a client sends `tools/call` for `read` to `/mcp` of the HTTP server
- **THEN** it gets the same result as over stdio

#### Scenario: Two copies
- **WHEN** two calls of one client reach two different copies of the server
- **THEN** both are served

## MODIFIED Requirements

### Requirement: Six tools
The MCP server SHALL speak MCP over stdio or over streamable HTTP and expose
exactly six tools: `exists`, `create`, `read`, `delete`, `create_table`, and
`list_tables`. Each tool SHALL have a description and a JSON Schema for its
input. `exists`, `read`, and `delete` take a table name and a key. `create`
takes a table name and a record. `create_table` takes a table name, a
partition key, and an optional sort key. `list_tables` takes nothing and
returns the tables with their keys. The key and the record have the same
shape as in the coordinator API.

#### Scenario: Tool list
- **WHEN** the client asks for the list of tools
- **THEN** it gets `exists`, `create`, `read`, `delete`, `create_table`, and `list_tables`, each with a description and an input schema, and no other tool

#### Scenario: Invalid arguments
- **WHEN** the client calls a tool without a required argument
- **THEN** the call is rejected against the schema and no request reaches the coordinator

### Requirement: No authorization of its own
The MCP server SHALL NOT check who calls it. Over stdio, anyone who starts the
process can use all six tools. Over HTTP, the only caller is the gateway,
which checks the JWT before the call; anyone with a valid JWT can use all six
tools, including `delete`, on all tables. The values of the records are
passed to the agent as they are.

#### Scenario: Delete is allowed
- **WHEN** the agent calls `delete` for an existing key
- **THEN** the record is deleted
