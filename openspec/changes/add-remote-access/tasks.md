## 1. Cloud Map SRV records

- [x] 1.1 Check in the AWS docs whether one ECS service with awsvpc networking can register an A and an SRV record; write the answer (and the internal NLB fallback if the answer is no) in `design.md`
- [x] 1.2 Add the SRV record and the container name and port to the coordinator's service registry in `iac/app.yaml`; verify with `aws servicediscovery discover-instances` that the port is returned, and that a shard still resolves `coordinator.capstone.local`
- [ ] 1.3 Give the coordinator a security group rule that accepts the gateway's VPC link on port 8080; verify the existing tests and the benchmark stack still pass

## 2. Login

- [x] 2.1 Add `iac/auth.yaml` with a Cognito user pool, an app client, and a hosted login; verify with `cfn-lint` and one test user that gets a JWT
- [ ] 2.2 Document how a user gets a token (a short README section); verify by following it from a clean shell

## 3. Gateway for the API

- [x] 3.1 Add `iac/gateway.yaml` with the HTTP API, a VPC link V2, a JWT authorizer, one route per record and table path to the coordinator, and no default route; verify with `cfn-lint`
- [x] 3.2 Deploy and verify with `curl`: no token gives 401, a valid token creates and reads a record, a missing table gives 404 with the coordinator's message, `/register-shard` and `/join-shard` give 404 and do not reach the coordinator (check the coordinator log)
- [ ] 3.3 Verify an expired token gives 401

## 4. MCP over HTTP

- [x] 4.1 In `src/capstone/mcp_server.py` choose the transport by an environment variable and run HTTP with `json_response=True` and `stateless_http=True`; verify tests: the six tools over HTTP give the same results as over stdio
- [ ] 4.2 Add the MCP ECS service, its Cloud Map SRV record, and a security group that accepts only the VPC link, to the templates; verify the service is healthy and its task is not reachable from another task
- [x] 4.3 Add the `/mcp` route to the gateway; verify with an MCP client that `tools/list` returns six tools and a `create` then `read` works, and that a call without a token gives 401
- [x] 4.4 Verify two tasks of the MCP service serve calls of one client

## 5. Docs

- [x] 5.1 Write the new ADR that replaces ADR-0010 on how users reach the store (gateway, JWT, routes, accepted risks) and mark ADR-0010 as replaced
- [ ] 5.2 Update `README.md`, `docs/McpAws.md`, and `docs/defense/M4.md` to the gateway path; verify the commands in them against the deployed stack
