## Context

See proposal.md - Why. [ADR-0014](../../../adrs/0014-autoscaling-mechanism.md)
fixes the mechanism (Application Auto Scaling with a custom resource), how a
shard is started, and how it joins the ring. A shard keeps one leader and two
followers ([ADR-0008](../../../adrs/0008-replica-synchronisation.md)).

## Goals / Non-Goals

**Goals:** scale out by one shard when the p99 alarm fires, and report
the progress through `GET`.

**Non-Goals:** scale in, changing the number of replicas of a shard.

## Decisions

The mechanism and its alternatives are in ADR-0014. Below is only what the
code and the templates need on top of it.

- `iac/app.yaml` takes `ShardIds`, the list of all shards up to the maximum,
  and builds the replica stacks with `Fn::ForEach`. The role of a replica
  comes from its name. `iac/replica.yaml` gets a parameter for the desired
  count of its service: 1 for the shards up to the minimum, 0 for the others.
- The scalable target has a minimum of 2 and a maximum of 3 shards, so
  `ShardIds` is `1,2,3`.
- `PATCH` sets the desired count of the three services of the next shard
  from 0 to 1. It does not wait for the shard to join: `GET` shows the
  progress.
- `actualCapacity` is the length of the list that the new coordinator endpoint
  `GET /get-shards` returns (the name follows `/register-shard` and
  `/join-shard`). `desiredCapacity` is the number of shards whose services
  have the desired count 1.
- API Gateway calls a Lambda function. The function uses the ECS API:
  `DescribeServices` for `GET`, `UpdateService` for `PATCH`. `GET` also calls `/get-shards` of the
  coordinator, so the function runs in the private subnet of the coordinator,
  and the coordinator security group accepts the function's security group on
  port 8080. The ECS API is reached through the NAT Gateway.
- The policy is step scaling, attached to the scalable target. Its alarm is
  the existing p99 alarm in `iac/monitoring.yaml`. The policy is added to its
  actions, next to the SNS topic. A composite alarm is not used: it cannot
  have an Application Auto Scaling action (ADR-0014, "Why one alarm").
  Target tracking is not used: p99 does not fall in proportion to the number
  of shards, and it also removes capacity, which ADR-0014 leaves out. One
  step: the alarm in `ALARM` adds one shard. `Cooldown` is 300 seconds (the
  AWS default). It is a start value: task 4.2 measures the time from `PATCH`
  to a joined shard, and the value is set again from it. The same task checks
  whether the alarm calls the policy again while it stays in `ALARM`.

## Risks / Trade-offs

- [`aws cloudformation package` may not rewrite `TemplateURL` inside
  `Fn::ForEach`] → check this first (task 1.1). If it does not, the child
  template URL must be written by hand.
- [The endpoint contract comes from the sample repository
  `aws-auto-scaling-custom-resource`, not from the AWS user guide] → measure
  how often AWS calls `GET`, what it does while the status is `Pending` or
  `InProgress`, the timeout of a call, and whether it limits `desiredCapacity`
  to the minimum and the maximum (task 4.2).
- [The coordinator is the limit in the benchmark (100% CPU, shards 4–7%), so a
  new shard may not lower the p99, and `/join-shard` closes the write gate
  while it migrates, so the p99 of writes grows for that time] → known drawback in
  ADR-0014. Task 5.1 checks whether the p99 falls after the shard joins.
- [Open: what `PATCH` returns and what `GET` reports as `scalingStatus` when
  `desiredCapacity` is above the maximum or more than one above the current
  count, and how Application Auto Scaling reacts to an error or to `Failed`]
  → not decided. Task 4.2 measures the reaction of AWS, then this is decided.
- [An alarm that fires again while a shard is joining would add another
  shard] → the cooldown of the policy, and `PATCH` ignores a
  `desiredCapacity` that is already running.
- [A deploy updates every ECS service, and CloudFormation sets `DesiredCount`
  from the template, so it stops the shards above the minimum that scaling
  added] → accepted in ADR-0014. If the alarms are still in `ALARM`, the
  policy adds the shards again. Task 5.3 checks it.
