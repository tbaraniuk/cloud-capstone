# Cloud Capstone

## 1st Milestone

What have been done:
- Created managed policy for reading EC2 resources;
- Created role for reading only EC2 resources using managed policy;
- Using stack nested layer created the VPC with private and public subnets;

## Deploy

The stack runs in eu-north-1 on ECS Fargate: one coordinator, two shards (and
their replicas), one EFS file system for the coordinator, Cloud Map names
like `coordinator.capstone.local`. The deploy runs only from GitHub.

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

To call the API, start the client task and open a shell in it with ECS Exec.
`ClientTaskDefinitionArn`, `PrivateSubnetId`, and `ClientSecurityGroupId` are
outputs of the stack too:

```bash
aws ecs run-task --cluster <ClusterName> --task-definition <ClientTaskDefinitionArn> --launch-type FARGATE --enable-execute-command --network-configuration "awsvpcConfiguration={subnets=[<PrivateSubnetId>],securityGroups=[<ClientSecurityGroupId>]}"
```

```bash
aws ecs execute-command --cluster <ClusterName> --task <task-id> --container client --interactive --command "/bin/sh"
```

Inside, use the `curl` calls from "Call the API" with
`http://coordinator.capstone.local:8080` instead of `localhost:9000`. Stop the
client task when done (`aws ecs stop-task`).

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

An AI agent uses the store through four tools: `exists`, `create`, `read`,
`delete` (ADR-0010). The server speaks MCP over stdio and calls the
coordinator. Start the coordinator and the shards first (see "Run locally"),
and register a table: the agent can not create tables.

`COORDINATOR_URL` is the address of the coordinator (default
`http://127.0.0.1:8000`). To connect Claude Code:

```bash
claude mcp add --scope local capstone-store -e COORDINATOR_URL=http://127.0.0.1:9000 -- uv run --directory "$PWD" python -m capstone.mcp_server
```

Restart the Claude Code session, check that `capstone-store` is connected in
`/mcp`, and ask the agent to create and read a record in your table. A missing
record or table is shown to the agent as an error.

There is no authorization: whoever starts the process can use all four tools,
including `delete`, and the stored values are trusted (ADR-0010).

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
