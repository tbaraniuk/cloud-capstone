# ADR-0016: How users reach the store

- **Milestone:** M4 — Monitoring and handling failures
- **Replaces:** the "Who can reach the store" decision of [ADR-0010](0010-agent-boundaries.md)

## Glossary

- **API Gateway (HTTP API):** an AWS service that is the public HTTPS entrance
  of an API. It checks the login, then forwards the request to a service.
- **VPC link:** a private connection from API Gateway into a VPC. The
  coordinator keeps no public address.
- **Cloud Map:** the AWS service where ECS registers tasks by name. API
  Gateway asks it for the address of a healthy task.
- **SRV record (Service record):** a DNS record that says where a service
  runs: the address and the port. An A record holds only the address, and the
  gateway needs the port too.
- **Cognito:** the AWS service that keeps users and logs them in.
- **JWT (JSON Web Token):** a signed token that Cognito gives to a logged-in
  user. It has an expiry time, one hour by default. The gateway checks the
  signature and the expiry.
- **Load balancer:** a service with one stable address. It takes each request
  and passes it to one of several running copies of a service, and only to a
  copy that passes its health check. A task that is replaced gets a new IP, so
  the caller keeps using the address of the load balancer. We use none in the
  chosen design; they appear only in the rejected options.
- **ALB (Application Load Balancer):** a load balancer that reads HTTP. It can
  route by path or header and serves HTTPS. It must stand in public subnets of
  two zones, and on our own domain it needs a certificate. It does not check
  logins.
- **NLB (Network Load Balancer):** a load balancer that passes TCP
  connections without reading them. It can be internal, with no public
  address, so the VPC link can point at it.
- **SSM tunnel (Systems Manager):** a port forwarding session of AWS Systems
  Manager Session Manager. It opens a local port on the user's machine that
  leads to the coordinator inside the VPC. Used in ADR-0010.

## Context

Users must reach the store from any machine, only through the API and MCP. The
SSM tunnel needs an AWS identity, a plugin, and a started client task for each
user, and it gives the whole coordinator API to a local port.

## Decision

- **Entrance:** one API Gateway HTTP API. It reaches the coordinator and the
  MCP server through a VPC link and Cloud Map. Neither has a public address.
- **Login:** a Cognito user pool. The gateway accepts only a valid JWT.
- **Routes:** `/create`, `/read`, `/exists`, `/delete`, `/create-table`,
  `/list-tables`, and `/mcp`. Nothing else is routed, so `register-shard`,
  `join-shard`, and the health endpoints answer 404 at the gateway.
- **MCP server:** a separate ECS service over streamable HTTP, without
  sessions. It accepts connections only from the VPC link and does not check
  the token itself.

### Where it runs

```mermaid
flowchart LR
    U["User or MCP client"]
    C["Cognito user pool"]
    subgraph AWS
        G["API Gateway HTTP API<br/>(public HTTPS, checks the JWT)"]
        subgraph VPC["VPC (no public addresses)"]
            M["MCP server<br/>(ECS service)"]
            K["Coordinator<br/>(ECS service)"]
        end
    end
    U -- "1. log in" --> C
    C -- "2. JWT" --> U
    U -- "3. request + JWT" --> G
    G -- "4. VPC link + Cloud Map SRV<br/>/mcp" --> M
    G -- "4. VPC link + Cloud Map SRV<br/>/create, /read, ..." --> K
```

### How the token is checked

```mermaid
sequenceDiagram
    participant U as User
    participant C as Cognito
    participant G as API Gateway
    participant S as Coordinator or MCP server

    U->>C: log in
    C-->>U: JWT (expires in one hour)
    U->>G: request with header Authorization: Bearer JWT
    G->>G: route exists? no: 404
    G->>G: signature (Cognito keys) and expiry valid? no: 401
    G->>S: forward through the VPC link
    S-->>G: answer
    G-->>U: answer
```

The service behind the gateway never sees the check. It trusts that only the
gateway reaches it.

## Consequences

- Any user with a valid login can use all six tools, including `delete` and
  `create_table`, on all tables. There are no permissions per user or per
  table.
- A leaked token works until it expires, one hour by default. Nothing in our
  code can cancel it earlier.
- The agent can not change the cluster, even with a direct `curl`: the
  cluster routes do not exist at the gateway. In ADR-0010 a local port gave
  the whole coordinator API.
- The MCP server trusts the gateway. If its security group is wrong, a caller
  in the VPC can use it without a token.
- The coordinator needs an SRV record next to its A record. The shards and the
  benchmark use the A record. Cloud Map allows both on one ECS service with
  awsvpc networking (checked in the AWS docs).
- A user in an MCP client pastes a token from the Cognito login into the
  header. Full OAuth discovery for MCP clients is not built.
- The SSM tunnel stays in the templates only to debug the coordinator.

## Considered options

### How the gateway finds the coordinator

| # | How | Failure behaviour and cost | Limit |
|---|-----|---------------------------|-------|
| 1 | API Gateway, VPC link to Cloud Map with SRV records | The gateway sees which tasks are healthy. No extra resource that is billed per hour | The SRV record lives next to the A record. Cloud Map allows both with awsvpc (checked in the AWS docs) |
| 2 | API Gateway, VPC link to an internal NLB | The NLB has its own health check. One more resource that is billed per hour | Works without changing Cloud Map |
| 3 | The SSM tunnel of ADR-0010 | Does not run until a client task is started and a session is open | One AWS identity and one tunnel per user |

**Chosen: API Gateway with SRV records.** Users need no AWS identity, and no
load balancer sits between the gateway and the coordinator.

### Where the HTTPS entrance is

| # | Entrance | Requires | Limit |
|---|----------|----------|-------|
| 1 | API Gateway HTTP API | Nothing outside AWS: the HTTPS address and certificate are AWS's | An answer must come in one piece, so MCP runs without streaming |
| 2 | ALB in public subnets | A second public subnet, a domain, a certificate validated on that domain | A load balancer billed per hour. The ALB has no login, so the token check is in our code |
| 3 | REST API of API Gateway | Same as option 1 | Has API keys and response streaming, and we need neither |

**Chosen: API Gateway HTTP API.** It gives HTTPS and a login check without a
domain, a certificate, or a second public subnet.

### How a user logs in

| # | How | Token lifetime | Limit |
|---|-----|----------------|-------|
| 1 | Cognito user pool, JWT authorizer of the gateway | Expires by itself, one hour by default | A user needs a way to get a token for an MCP client |
| 2 | A Lambda authorizer that checks a static token | Until someone rotates it | A leaked token works until the rotation. The token list must be stored and kept |
| 3 | IAM, requests signed with SigV4 | Short-lived AWS credentials | Every user needs an AWS identity, which the tunnel already required |

**Chosen: Cognito with a JWT.** A leaked token stops working by itself, and
the gateway does the check, so we write no code for it.

### Which routes the gateway exposes

| # | Routes | What a user can do | Risk |
|---|--------|--------------------|------|
| 1 | Records, tables, and `/mcp` | Work with records and tables | A wrong `delete` loses a record, a wrong table definition stays |
| 2 | The whole coordinator API | Also register and join shards | A user or a leaked token can break the cluster |

**Chosen: records, tables, and `/mcp`.** Changes to the cluster do not come
from users.

### Who checks the token for `/mcp`

| # | How | Protects against | Limit |
|---|-----|------------------|-------|
| 1 | Only the gateway. The MCP service accepts only the VPC link | A call without a token | A wrong security group opens the MCP service to the VPC |
| 2 | The gateway and the MCP server (the SDK has a `TokenVerifier`) | A wrong security group | The issuer and the keys of Cognito are configured in two places |

**Chosen: only the gateway.** The MCP service has no public address, and its
security group is one rule, which the deployment check of the change verifies.
