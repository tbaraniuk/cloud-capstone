## Context

See proposal.md - Why. Today the coordinator is in a private subnet and is
registered in Cloud Map (`coordinator.capstone.local`) with an A record. The
MCP server runs on the machine of the user over stdio and reaches the
coordinator through an SSM tunnel (ADR-0010). The coordinator has no
authentication. The only public subnet holds the NAT Gateway.

## Goals / Non-Goals

**Goals:** a user logs in once and uses the API or an MCP client from any
machine; the cluster operations stay unreachable from outside; the same MCP
tools work over stdio and over HTTP.

**Non-Goals:** per-user permissions (every valid user may use every tool and
table), a custom domain, defence against prompt injection, changing the
coordinator, WAF rules, rate limits beyond the gateway default.

## Decisions

- **API Gateway HTTP API as the entrance.** It gives HTTPS on an AWS domain,
  so no domain and no certificate. *Alternative:* an ALB (Application Load
  Balancer) with a domain, which needs a second public subnet, a certificate
  validated on a domain, and costs about 16-20 USD a month while it runs.
  *Alternative:* a REST API, which has API keys and response streaming, but
  we need neither: with `json_response` every answer is one body.
- **VPC link V2 to Cloud Map with SRV records.** The gateway asks Cloud Map
  for the address and the port of a healthy task, so no load balancer sits
  between. The coordinator service gets an SRV record next to its A record,
  so the shards and the benchmark keep using the A name. *Alternative:* an
  internal NLB (Network Load Balancer) in front of the coordinator, which
  works without changing Cloud Map but is one more resource that costs money
  and has its own health check.
- **Cognito user pool with a JWT authorizer.** The gateway checks the
  signature, the issuer, the audience, and the expiry before the request goes
  on. A token lives for one hour, so a leaked token stops working without an
  action of ours. *Alternative:* a Lambda authorizer with static tokens: a
  leaked token works until someone rotates it. *Alternative:* IAM (SigV4):
  every user needs an AWS identity, which is what the tunnel required.
- **Only record and table routes are routed.** The gateway has one route per
  allowed path and no default route, so `/register-shard`, `/join-shard`, and
  the health endpoints return 404 at the gateway. The agent and the user can
  not change the cluster, even with a direct `curl`. This closes the gap of
  ADR-0010, where a local port gave the whole coordinator API.
- **MCP server as a second ECS service.** Same image as the coordinator, the
  command and one environment variable choose HTTP instead of stdio. It runs
  with `json_response=True` and `stateless_http=True`, so it keeps no session
  and the service can have more than one task. It does not check the token:
  its security group accepts only the VPC link, so every call has passed the
  JWT authorizer. *Alternative:* verify the JWT in the MCP server too
  (`TokenVerifier` of the SDK), which protects against a misconfigured
  security group but doubles the places that know the issuer.
- **Tools unchanged.** The six tools of the stdio mode are the tools of the
  HTTP mode. A call goes to the coordinator by its private name
  `coordinator.capstone.local`, as before.
- **The SSM tunnel and the client task stay in the templates** as a way to
  debug the coordinator, but they are not the way users reach the store.

## Risks / Trade-offs

- [A valid JWT gives every tool, including `delete` and `create_table`, on
  every table] → accepted, written in the new ADR. The client of the user can
  still ask before `delete`.
- [API Gateway timeout is 29 seconds] → the coordinator answers in
  milliseconds, so a call that takes longer is already a failure. Response
  streaming is not used.
- [Cloud Map may not allow an A and an SRV record on one ECS service with
  awsvpc networking] → checked (task 1.1): the ECS service discovery page says
  that with awsvpc "you can create any combination of A or SRV records for each
  service task" and that SRV needs a port. The internal NLB is not needed.
- [Users need a way to get a JWT in an MCP client] → the Cognito hosted login
  gives a token to paste into the header of the client. Full OAuth discovery
  for MCP clients is not built.
- [The gateway adds a public attack surface] → only six routes and `/mcp`,
  the JWT is checked before anything runs, the stage has a request rate limit.
- [The coordinator has no authentication of its own] → its security group
  accepts only the shards, the client task, the MCP service, and the VPC link.

## Migration Plan

1. Add SRV records to the coordinator and check that the shards still work.
2. Deploy Cognito, the VPC link, and the gateway with the coordinator routes.
   Check the API with a JWT.
3. Deploy the MCP service and the `/mcp` route. Check with an MCP client.
4. Write the new ADR and update the docs. Rollback of any step: delete the
   new stack; the tunnel path still works.
