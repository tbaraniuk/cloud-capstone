# ADR-0007: Compute

- **Milestone:** M2 — Sharding the load

## Context

The coordinator and the shards must run in the private subnet. We must
decide what runs them and how a new version is deployed.

## Decision

**EC2** (option 1) for the coordinator and the shards.

We first chose ECS (Elastic Container Service) on Fargate (option 3). The
sandbox permissions do not allow it: no IAM role trusts
`ecs-tasks.amazonaws.com`, and we cannot create one (`iam:CreateRole` is
denied). Fargate needs this execution role to pull the image from ECR
(Elastic Container Registry) and to write logs to CloudWatch. See
[the check](../docs/AppSandbox.md).

A `run-instances --dry-run` shows that we may start EC2 instances.

How we run it:

- Three instances: the coordinator, shard 1, and shard 2.
- Each process runs in Docker, from one image.
- UserData pulls the public image from ghcr.io (GitHub Container
  Registry).
- Instances have fixed private IPs. A shard registers by IP.
- The coordinator files are stored on the root disk of its instance. We
  first chose EFS (Elastic File System), but the sandbox denies
  `elasticfilesystem:CreateFileSystem`.

## Considered options

### Option 1: EC2

We create virtual machines and run the processes on them.

**Pros**
- Fewer new concepts.
- The IP address stays the same while the instance lives.

**Cons**
- We install Python and the code, and restart failed processes ourselves.
- UserData does not run again on update, so deploying a new version needs
  its own mechanism.

### Option 2: ECS on EC2

ECS runs the containers on virtual machines that we create.

**Pros**
- Same deploy model as Fargate.

**Cons**
- We manage and pay for the instances.
- The instances need their own IAM instance profile.

### Option 3: ECS on Fargate

ECS runs the containers, and AWS provides the servers under them.

**Pros**
- A failed container is replaced automatically.
- A new version is a new image.

**Cons**
- Needs Docker, an ECR (Elastic Container Registry) repository, and an
  execution role.
- A new task gets a new IP address and an empty disk.

## Consequences

- We install the code and restart failed processes ourselves.
- Deploying a new version needs its own mechanism.
- A replaced shard keeps its address and loses its data.
- A replaced coordinator loses the tables and the list of shards.
