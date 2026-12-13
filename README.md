# Cloud Capstone

## 1st Milestone

What have been done:
- Created managed policy for reading EC2 resources;
- Created role for reading only EC2 resources using managed policy;
- Using stack nested layer created the VPC with private and public subnets;

## 3rd Milestone: what changed since M2

- Each shard is a replica set: a leader and two followers (N = 3, W = 2,
  R = 2; ADR-0008). The leader keeps writes in a log file on its disk
  (ADR-0009) and the followers copy it. Nobody becomes leader when the
  leader stops.
- A write is confirmed when two of the three replicas have it on disk.
- The coordinator reads from two replicas, spread over all three. When they
  differ, the leader confirms the newer record first (read repair).
- On AWS there are six replica services (one task each) instead of two shard
  services.
- Benchmark results compared with M2: `docs/Benchmark.md`
  (`local-replicated`, `fargate-replicated`).

## Deploy

The stack runs in eu-north-1 on ECS Fargate: one coordinator, two shards (and
their replicas), one EFS file system for the coordinator, Cloud Map names
like `coordinator.capstone.local`. A third shard is defined with no tasks
(ADR-0014). Users reach the stack through an API Gateway with a Cognito
login, and an MCP server runs as a service of two tasks (ADR-0016). The
deploy runs only from GitHub.

1. Push to `main`. CI builds the image and pushes it to ghcr.io under the
   tag of the commit.
2. Run the **Deploy** workflow (Actions → Deploy → Run workflow, branch
   `main`). It uploads the templates to the bucket
   `capstone-cfn-templates-<account-id>` and deploys the stack `capstone`
   with the digest and the tag (the SHA of the commit) of that image.

The first deploy creates everything. A failed create is deleted by the
workflow, so you can run it again.

### Update

Push a new commit, wait for CI, run **Deploy** again. A new tag replaces
every task; the old task stops before the new one starts.

### Verify

Credentials come from `.env` (Learner Lab → AWS Details → AWS CLI):

```bash
set -a; source .env; set +a
aws cloudformation describe-stacks --stack-name capstone --query 'Stacks[0].Outputs'
```

Every service of the cluster (`ClusterName`) must show `runningCount` =
`desiredCount`:

```bash
aws ecs describe-services --cluster <ClusterName> --services $(aws ecs list-services --cluster <ClusterName> --query 'serviceArns' --output text) --query 'services[].[serviceName,runningCount,desiredCount]'
```

To call the API, get the `ApiUrl` output and a token (see "Login (Cognito)"),
then use the `curl` calls from "Call the API" with `$API` instead of
`localhost:9000` and the header `Authorization: Bearer $TOKEN`:

```bash
API=$(aws cloudformation describe-stacks --stack-name capstone --query "Stacks[0].Outputs[?OutputKey=='ApiUrl'].OutputValue" --output text)
curl -X POST "$API/list-tables" -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' -d '{}'
```

The gateway routes only `/create`, `/read`, `/exists`, `/delete`,
`/create-table`, `/list-tables`, and `/mcp`; the other paths answer 404. Details
and checks: `docs/RemoteAccess.md`.

### Delete

```bash
aws cloudformation delete-stack --stack-name capstone
aws cloudformation wait stack-delete-complete --stack-name capstone
```

This removes everything in the stack, including the EFS file system (tables
and shard list are lost). The image and the template bucket stay.

## Run locally

```bash
uv sync
```

Start each process in its own terminal. The coordinator goes first: a shard
tries to register only once, when it starts.

```bash
uv run uvicorn capstone.coordinator:app --port 9000
```

```bash
COORDINATOR_URL=http://127.0.0.1:9000 SHARD_ADDRESS=http://127.0.0.1:9001 uv run uvicorn capstone.shard:app --port 9001
```

```bash
COORDINATOR_URL=http://127.0.0.1:9000 SHARD_ADDRESS=http://127.0.0.1:9002 uv run uvicorn capstone.shard:app --port 9002
```

The coordinator saves tables and shard addresses to `tables.json` and
`shards.json` in the current directory (`TABLES_FILE`, `SHARDS_FILE` change
the paths). Shards keep records in memory. Delete both files to start over.

### Replicated shards

Each shard can be a replica set of three processes: a leader and two
followers. All three need `SHARD_NAME` and `DATA_DIR` (their own directory);
the leader has `ROLE=leader`, a follower has `ROLE=follower` and
`LEADER_ADDRESS`. Only the leader gets `COORDINATOR_URL` and registers. Shard
1 (one leader and two followers; do the same for `shard-2` on other ports):

```bash
ROLE=follower SHARD_NAME=shard-1 DATA_DIR=/tmp/s1b LEADER_ADDRESS=http://127.0.0.1:9001 SHARD_ADDRESS=http://127.0.0.1:9011 uv run uvicorn capstone.shard:app --port 9011
```

```bash
ROLE=follower SHARD_NAME=shard-1 DATA_DIR=/tmp/s1c LEADER_ADDRESS=http://127.0.0.1:9001 SHARD_ADDRESS=http://127.0.0.1:9012 uv run uvicorn capstone.shard:app --port 9012
```

```bash
ROLE=leader SHARD_NAME=shard-1 DATA_DIR=/tmp/s1a COORDINATOR_URL=http://127.0.0.1:9000 SHARD_ADDRESS=http://127.0.0.1:9001 uv run uvicorn capstone.shard:app --port 9001
```

A write needs two of three replicas (W = 2). On AWS the deploy above starts
all six replicas; a replaced replica task starts with an empty disk and
catches up from the leader.

### Verify replication

Register a table and create a record (see "Call the API"). Then stop
replicas one by one and call `/read` and `/create` after each step. On a
local run, stop a process with Ctrl+C and start it again with its command
above. On AWS, set `desiredCount` of the replica service to 0 and back to 1
(find the service with `aws ecs list-services --cluster <ClusterName>`; its
name contains the replica name, for example `shard-1-b`):

```bash
aws ecs update-service --cluster <ClusterName> --service <service> --desired-count 0
```

| Step | Read | Write |
|---|---|---|
| One follower stopped | succeeds | succeeds |
| Both followers stopped | fails with HTTP 503 | fails with HTTP 503 |
| Leader stopped | succeeds if both followers hold the same record, else 503 | fails with HTTP 503 |

The reads and writes of the other shard are not affected. After you start
the replicas again, a record confirmed before the stop is still returned. The
leader removes a stopped follower from its list after `FOLLOWER_TIMEOUT`
(15 s), and the follower rejoins after it has caught up.

### Call the API

Register a table (`sort_key` is optional):

```bash
curl -X POST localhost:9000/create-table -H 'content-type: application/json' -d '{"name": "orders", "partition_key": "user_id", "sort_key": "created_at"}'
```

Create (or replace) a record. Key attributes must be strings:

```bash
curl -X POST localhost:9000/create -H 'content-type: application/json' -d '{"table": "orders", "record": {"user_id": "42", "created_at": "2026-12-04", "total": 10}}'
```

Read, check, and delete it:

```bash
curl -X POST localhost:9000/read -H 'content-type: application/json' -d '{"table": "orders", "key": {"user_id": "42", "created_at": "2026-12-04"}}'
```

```bash
curl -X POST localhost:9000/exists -H 'content-type: application/json' -d '{"table": "orders", "key": {"user_id": "42", "created_at": "2026-12-04"}}'
```

```bash
curl -X POST localhost:9000/delete -H 'content-type: application/json' -d '{"table": "orders", "key": {"user_id": "42", "created_at": "2026-12-04"}}'
```

## MCP server

An AI agent uses the store through six tools: `exists`, `create`, `read`,
`delete`, `create_table`, `list_tables` (ADR-0010). The server speaks MCP over stdio and calls the
coordinator. Start the coordinator and the shards first (see "Run locally").
The agent can create tables and list them itself.

`COORDINATOR_URL` is the address of the coordinator (default
`http://127.0.0.1:8000`). To connect Claude Code to a local run:

```bash
claude mcp add --scope local capstone-store -e COORDINATOR_URL=http://127.0.0.1:9000 -- uv run --directory "$PWD" python -m capstone.mcp_server
```

Restart the Claude Code session, check that `capstone-store` is connected in
`/mcp`, and ask the agent to create and read a record in your table. A missing
record or table is shown to the agent as an error.

There is no authorization: whoever starts the process can use all six tools,
including `delete`, and the stored values are trusted (ADR-0010).

### MCP on AWS

On AWS the MCP server is a service behind the gateway at `$API/mcp` (MCP over
HTTP, ADR-0016). Get a token (see "Login (Cognito)"); it is valid for one hour,
so repeat this when it expires:

```bash
claude mcp add --transport http capstone-remote "$API/mcp" --header "Authorization: Bearer $TOKEN"
```

Every user with a valid token has all six tools on all tables.

## Login (Cognito)

`iac/auth.yaml` is a nested stack of `capstone`; `UserPoolId` and `ClientId` are
outputs of the root stack. Only an administrator creates users.

```bash
aws cloudformation describe-stacks --stack-name capstone --query 'Stacks[0].Outputs'
aws cognito-idp admin-create-user --user-pool-id <UserPoolId> --username <email> --message-action SUPPRESS
aws cognito-idp admin-set-user-password --user-pool-id <UserPoolId> --username <email> --password '<password>' --permanent
```

Every route needs the scope `openid`, so the gateway takes the access token of the
hosted login, not the `IdToken` and not the token of `initiate-auth` (it has no
`openid`). Open the `LoginUrl` output in a browser and log in. The browser is
sent to `http://localhost/callback?code=<code>`; the page does not load, copy
`<code>` from the address bar. Exchange it for a token (valid for one hour):

```bash
curl -s -X POST <TokenUrl> -d grant_type=authorization_code -d client_id=<ClientId> -d redirect_uri=http://localhost/callback -d code=<code>
```

Send the `access_token` as `Authorization: Bearer <token>`. A code works once.
The Telegram bot has its own client and a token with another scope, which only
`/list-tables` accepts (`add-ops-agent`).

## Benchmark

Locust workloads A (50% read) and B (95% read); parameters and results are in
`docs/Benchmark.md`. Load the records first (again after a shard restart:
records are in memory), then run a workload:

```bash
uv run python benchmark/load.py http://127.0.0.1:9000
```

```bash
uv run locust -f benchmark/locustfile.py WorkloadA --host http://127.0.0.1:9000 --headless -u 10 -r 100 -t 3m
```

On AWS, deploy the `capstone` stack first. CI pushes the benchmark image as
`ghcr.io/<owner>/<repo>:<sha>-benchmark`, where `<sha>` is the `ImageTag` of the
deploy. Deploy `iac/benchmark.yaml` as a separate stack:

```bash
aws cloudformation deploy --template-file iac/benchmark.yaml --stack-name capstone-benchmark --capabilities CAPABILITY_IAM --parameter-overrides ImageUri=ghcr.io/<owner>/<repo>:<sha>-benchmark
```

Start one task in the private subnet and in the client security group (outputs
`PrivateSubnetId` and `ClientSecurityGroupId` of the `capstone` stack).
`--overrides` replaces the command: the load step, then the 8 runs of 3 minutes.
Save the JSON below as `overrides.json`:

```json
{"containerOverrides": [{"name": "locust", "command": ["sh", "-c", "python load.py http://coordinator.capstone.local:8080; for w in WorkloadA WorkloadB; do for u in 1 10 50 100; do echo \"===== $w $u users\"; locust -f locustfile.py $w --host http://coordinator.capstone.local:8080 --headless -u $u -r 100 -t 180s --only-summary; done; done"]}]}
```

```bash
aws ecs run-task --cluster capstone-benchmark --task-definition capstone-benchmark --launch-type FARGATE --network-configuration "awsvpcConfiguration={subnets=[<PrivateSubnetId>],securityGroups=[<ClientSecurityGroupId>]}" --overrides file://overrides.json
```

The run takes about 30 minutes. Read the output from the log group
`/capstone/benchmark`, stream `locust/locust/<task id>`. The load step line
appears only when the load step ends (Python buffers its output). Delete the
`capstone-benchmark` stack after the runs:

```bash
aws cloudformation delete-stack --stack-name capstone-benchmark
```
