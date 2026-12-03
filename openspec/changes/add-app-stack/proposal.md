## Why

M2 task 5 asks to define the infrastructure with IaC. Only the network
exists, so there is nowhere to run the coordinator and the shards
(ADR-0007: EC2).

## What Changes

- Add one Docker image for both the coordinator and the shards, published
  to ghcr.io (GitHub Container Registry).
- Add `iac/app.yaml`, a child of `root.yaml`: one coordinator instance, two
  shard instances, a bastion, security groups, and an EFS (Elastic File
  System) disk for the coordinator files.
- Pass the parameters of `app.yaml` through `iac/root.yaml`.
- Add a GitHub Actions workflow: tests, `cfn-lint`, build the image, and
  push it from `main`.
- Set `EnableDnsHostnames` on the VPC.
- The shard retries registration until it succeeds.

- Add a manually started workflow that deploys the root stack.

Out of scope: automatic deploy, updating the containers from a pipeline, the YCSB (Yahoo! Cloud
Serving Benchmark) runner and benchmark (task 7), autoscaling.

## Capabilities

### New Capabilities

- `app-stack`: how the coordinator and the shards are deployed, reach each
  other, and are torn down.

### Modified Capabilities

- `shard-membership`: registration is retried. This capability is
  introduced by the pending change `add-sharded-coordinator`.

## Impact

- New files: `Dockerfile`, `iac/app.yaml`, `.github/workflows/ci.yml`,
  `.github/workflows/deploy.yml`.
- Changed files: `iac/root.yaml`, `iac/network.yaml`, the shard code,
  `README.md`.
- Depends on `add-sharded-coordinator` being implemented first.
- EC2 instances, the NAT Gateway, and EFS are billed against the sandbox
  credit ceiling while the stack exists.
