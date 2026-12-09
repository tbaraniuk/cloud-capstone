## Why

ADR-0007 chose EC2 because the AWS Academy sandbox did not allow the ECS
(Elastic Container Service) task execution role. The project now runs in the
user's own account (region eu-north-1), where IAM roles can be created. On
EC2 a new image tag replaces the instances, and the coordinator loses its
files, so a deploy does not roll out a new version.

## What Changes

- The coordinator and each shard run as an ECS service on Fargate in the
  private subnet. Each shard is its own service with one task, so it keeps its
  own name.
- AWS Cloud Map gives each service a stable DNS name. The coordinator and the
  shards find each other by name, not by a fixed IP.
- An EFS (Elastic File System) file system holds the coordinator files
  (`tables.json`, `shards.json`). Each node gets its own EFS access point.
  The coordinator's is mounted now; the shard access points come with
  replication (`add-replication`).
- The bastion, SSH, and the key pair are removed. You open a shell in a
  container with ECS Exec. The client for manual requests and verification
  runs as a one-off Fargate task in the client security group.
- Every deploy passes the SHA of its commit as the image tag. A new tag
  creates a new task definition revision, and ECS replaces the tasks.
- The stack creates the task execution role and the task role (ECS Exec
  needs it).
- **BREAKING**: the parameters `KeyName` and `SshCidr` and the GitHub
  variables `KEY_NAME` and `SSH_CIDR` are removed.
- ADR-0007 is replaced by a new decision.

Out of scope: autoscaling, a load balancer, replication code and its
storage (`add-replication`), moving data from the EC2 stack (the stack is
created again).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

`openspec/specs/` is still empty; `app-stack` is introduced by the pending
change `add-app-stack`.

- `app-stack`: tasks instead of instances, DNS names instead of fixed
  addresses, a shell through ECS Exec and a client task instead of SSH
  through a bastion, coordinator files on EFS, and a rollout on every deploy.

## Impact

- Changed files: `iac/app.yaml` (rewritten), `iac/root.yaml` (parameters),
  `.github/workflows/deploy.yml`, `README.md`, the ADR.
- `iac/benchmark.yaml`: the default `CoordinatorUrl` is the old fixed IP and
  becomes the DNS name of the coordinator.
- No code change is expected: shard and coordinator addresses already come
  from environment variables.
- `add-replication` assumes instances, fixed IPs, and the root disk. Its
  `app-stack` delta and its infrastructure design must be revised after this
  change.
- Billed in the user's account while the stack exists: Fargate tasks, EFS,
  and the NAT Gateway.
