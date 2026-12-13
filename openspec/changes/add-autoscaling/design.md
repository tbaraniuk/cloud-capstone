## Context

See proposal.md - Why. [ADR-0014](../../../adrs/0014-autoscaling-mechanism.md)
fixes the mechanism, how a shard is started, and how it joins the ring. A shard
keeps one leader and two followers
([ADR-0008](../../../adrs/0008-replica-synchronisation.md)).

## Goals / Non-Goals

**Goals:** start the next shard when the executor asks for it.

**Non-Goals:** scale in (see `add-ops-agent`), changing the number of replicas
of a shard, a scaling policy of AWS.

## Decisions

The mechanism and its alternatives are in ADR-0014. Below is only what the
code and the templates need on top of it.

- `iac/app.yaml` takes `ShardIds`, the list of all shards up to the maximum,
  and builds the replica stacks with `Fn::ForEach`. The role of a replica
  comes from its name. `iac/replica.yaml` gets a parameter for the desired
  count of its service: 1 for the shards up to the minimum, 0 for the others.
- The minimum is 2 and the maximum is 3 shards, so `ShardIds` is `1,2,3`.
  `iac/root.yaml` holds the list and passes it to every stack.
- The executor sets the desired count of the three services of the next shard
  from 0 to 1. It does not wait for the shard to join.
- The executor uses the ECS API: `DescribeServices` and `UpdateService`. It
  also calls the coordinator, so it runs in the private subnet of the
  coordinator, and the coordinator security group accepts the function's
  security group on port 8080. The ECS API is reached through the NAT Gateway.

## Risks / Trade-offs

- [`aws cloudformation package` may not rewrite `TemplateURL` inside
  `Fn::ForEach`] → checked (task 1.1).
- [The coordinator is the limit in the benchmark (100% CPU, shards 4–7%), so a
  new shard may not lower the p99, and `/join-shard` closes the write gate
  while it migrates, so the p99 of writes grows for that time] → known drawback in
  ADR-0014. Task 5.1 checks whether the p99 falls after the shard joins.
- [A deploy updates every ECS service, and CloudFormation sets `DesiredCount`
  from the template, so it stops the shards above the minimum that were
  added] → accepted in ADR-0014. If the p99 is still high, the agent proposes
  the shard again. Task 5.3 checks it.
