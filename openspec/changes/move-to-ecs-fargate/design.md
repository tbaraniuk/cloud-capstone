## Context

See proposal.md - Why. Today `app.yaml` creates three EC2 instances and a
bastion with fixed private IPs. The coordinator keeps `tables.json` and
`shards.json` on the root disk. A shard registers itself with the address
from `SHARD_ADDRESS`. `network.yaml` has one public and one private subnet
in one availability zone, and a NAT Gateway. The image on ghcr.io is public.

## Goals / Non-Goals

**Goals:** meet the `app-stack` spec on Fargate with the smallest set of
resources.

**Non-Goals:** a load balancer, autoscaling, storage for shard data
(`add-replication`), changes to `benchmark.yaml` other than the default
coordinator address.

## Decisions

- **One ECS service per node**, each with `desiredCount: 1`: `coordinator`,
  `shard-1`, `shard-2`. A shard owns a range of keys and registers under its
  own address, so its tasks are not interchangeable. *Alternative:* one
  service with N tasks; the shard would not know which one it is, and the
  code would have to hand out identities.
- **Cloud Map private DNS namespace** with one service per ECS service. ECS
  registers the IP of a task when it starts and removes it when it stops.
  `SHARD_ADDRESS` and `COORDINATOR_URL` become DNS names. A short TTL makes a
  replaced task visible quickly. The shard already retries registration, so
  a name that does not resolve for a moment is not an error.
- **One EFS file system**, one mount target in the private subnet, encrypted
  in transit. Each node gets its own access point with its own root
  directory. Only the coordinator's access point is mounted now. The file
  system accepts NFS (Network File System, port 2049) only from the
  coordinator's security group. *Alternative:* the 20 GiB task storage that
  every Fargate task has; it is lost when the task stops.
- **ECS Exec** replaces SSH: `enableExecuteCommand` on the services, and a
  task role with the `ssmmessages` permissions. The tasks reach the SSM
  (AWS Systems Manager) service through the NAT Gateway.
- **Client task:** a task definition for the client, started by hand with
  `aws ecs run-task` in the client security group, as in `benchmark.yaml`. It
  stays running so that you can open a shell in it with ECS Exec. The
  security group of the bastion becomes the client security group.
- **Rollout:** the deploy workflow passes the SHA of its commit as `ImageTag`
  on every run. A new tag changes the task definition, and ECS replaces the
  tasks. `minimumHealthyPercent: 0` and `maximumPercent: 100` make the old
  task stop before the new one starts, so two coordinators never write to
  the same files. *Alternative:* the default (new before old); it can run two
  coordinators on one EFS directory.
- **Roles:** an execution role with `AmazonECSTaskExecutionRolePolicy` (the
  image is public, so no secret), and a task role for ECS Exec. The role of
  the CI user needs `iam:PassRole` for both.
- **Platform:** x86_64, because CI builds the image on `ubuntu-latest`.
- **Logs:** one CloudWatch log group, one stream prefix per service.
- **Security groups:** the coordinator, shard, and client groups keep their
  rules for port 8080; the SSH rules go.

## Risks / Trade-offs

- [The SCP of this account may forbid ECS, EFS, or Cloud Map in eu-north-1] →
  Check before writing the templates (task 1.1).
- [Downtime on each rollout] → Accepted, as with EC2.
- [One mount target in one availability zone: if the zone fails, the
  coordinator cannot start] → Accepted: the network is in one zone.
- [A client that caches DNS reaches the old IP of a replaced task] → Short
  TTL; the shard registers again by name.
- [EFS is slower than a local disk for each write of `tables.json`] →
  Measure with the M2 benchmark. The coordinator writes only when a table
  is registered.
- [A task cannot pull the image from ghcr.io] → ECS retries the start; the
  service shows the reason in its events.
- [`add-replication` assumes instances and fixed IPs] → Revise its
  `app-stack` delta and design after this change.

## Migration Plan

Delete the EC2 stack if it exists; the coordinator files are lost, which is
accepted. Extend the CI user with the ECS, EFS, Cloud Map, and `iam:PassRole`
permissions. Let CI push the image, then deploy `root.yaml`. Rollback: deploy
again with the previous SHA.

## Open Questions

- The name of the namespace (for example `capstone.local`) and the TTL.
- The CPU and memory of the Fargate tasks. The EC2 `t3.micro` had 2 vCPU
  burstable and 1 GiB; the smallest Fargate size is 0.25 vCPU and 0.5 GiB.
- What the client task runs: the app image with `sleep infinity`, or an
  image with a client tool.
- Whether the new ADR edits ADR-0007 or is a new file.
