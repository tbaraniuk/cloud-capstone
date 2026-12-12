## Purpose

Lets users reach the store from any machine through an HTTPS API and through
MCP, with their own login, and keeps the cluster operations private.

## ADDED Requirements

### Requirement: One public entrance
The system SHALL expose the store only through an API Gateway HTTP API. The
coordinator and the MCP server SHALL have no public address. The MCP server
SHALL accept connections only from the gateway. The coordinator SHALL accept
connections only from the gateway and from services inside the VPC (the
shards, the MCP server, the client task, and the scaling Lambda functions).

#### Scenario: Direct access
- **WHEN** a client from the internet connects to the coordinator or the MCP server without the gateway
- **THEN** the connection is refused

### Requirement: Exposed routes
The gateway SHALL route `/create`, `/read`, `/exists`, `/delete`,
`/create-table`, and `/list-tables` to the coordinator, and `/mcp` to the MCP
server. The gateway SHALL NOT route `/register-shard`, `/join-shard`, or the
health endpoints.

#### Scenario: Record operation
- **WHEN** a logged-in user sends `POST /create` and then `POST /read` for the same key through the gateway
- **THEN** `/read` returns the record, with the same body and status as the coordinator gives

#### Scenario: Cluster operation
- **WHEN** a logged-in user sends `POST /register-shard` or `POST /join-shard` through the gateway
- **THEN** the gateway answers 404 and the coordinator receives no request

### Requirement: Login with a JWT
The gateway SHALL accept a request only with a valid JWT (JSON Web Token)
from the Cognito user pool of the system. A request with a missing, expired,
or foreign token SHALL be answered 401 without reaching the coordinator or
the MCP server.

#### Scenario: No token
- **WHEN** a client sends `POST /read` without an `Authorization` header
- **THEN** the gateway answers 401 and the coordinator receives no request

#### Scenario: Expired token
- **WHEN** a client sends a request with an expired JWT
- **THEN** the gateway answers 401

### Requirement: The same behavior as the coordinator
The gateway SHALL pass the request body to the coordinator unchanged and the
status and body of the answer back unchanged.

#### Scenario: Unknown table
- **WHEN** a logged-in user reads from a table that does not exist
- **THEN** the answer is 404 with the message of the coordinator
