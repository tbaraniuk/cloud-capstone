# Cloud Capstone

## 1st Milestone

What have been done:
- Created managed policy for reading EC2 resources;
- Created role for reading only EC2 resources using managed policy;
- Using stack nested layer created the VPC with private and public subnets;

## Deploy

Credentials come from `.env` (copied from Learner Lab → AWS Details → AWS CLI):

```bash
set -a; source .env; set +a
```

`root.yaml` references `network.yaml` by a local path, so the child template
is uploaded to S3 first:

```bash
aws s3 mb s3://capstone-cfn-templates-1
aws cloudformation package --template-file iac/root.yaml --s3-bucket capstone-cfn-templates-1 --output-template-file iac/packaged.yaml
aws cloudformation deploy --template-file iac/packaged.yaml --stack-name capstone
```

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
