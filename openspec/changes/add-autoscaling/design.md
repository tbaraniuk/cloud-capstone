## Context

See proposal.md - Why. [ADR-0014](../../../adrs/0014-autoscaling-mechanism.md)
fixes the mechanism, how a shard is started, and how it joins the ring. A shard
keeps one leader and two followers
([ADR-0008](../../../adrs/0008-replica-synchronisation.md)).

## Goals / Non-Goals

**Goals:** start the next shard when the p99 alarm fires, and stop one when
the quiet alarm fires.

**Non-Goals:** the ops agent (see `add-ops-agent`), changing the number of replicas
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
- The p99 alarm and the quiet alarm send to `AlarmTopic`. The subscription is
  in `iac/autoscaling.yaml`, so `monitoring.yaml` needs no ARN of the executor
  and the stacks have no cycle (`root.yaml` passes the topic ARN to
  autoscaling). The alarm names are mapped to the actions in `ALARM_ACTIONS`
  of `scaling.py`; the state OK and the other alarms of the topic are ignored.
- The quiet alarm needs every minute of N to have a p99 below the level
  (`DatapointsToAlarm` = N), and `TreatMissingData: notBreaching`: a minute
  without requests is not "low", and a crashed coordinator must not remove a
  shard.
- The result of an alarm goes to the chat `ChatId` (`NOTIFY_CHAT_ID`): the
  alarm has no `chat_id`, and the user should see an automatic change.
- The executor sets the desired count of the three services of the next shard
  from 0 to 1. It does not wait for the shard to join.
- The executor uses the ECS API: `DescribeServices` and `UpdateService`. It
  also calls the coordinator, so it runs in the private subnet of the
  coordinator, and the coordinator security group accepts the function's
  security group on port 8080. The ECS API is reached through the NAT Gateway.
- The executor is invoked asynchronously (SNS and the webhook), with no
  retries, so a failed removal is not repeated.

## Risks / Trade-offs

- [`aws cloudformation package` may not rewrite `TemplateURL` inside
  `Fn::ForEach`] → checked (task 1.1).
- [The coordinator is the limit in the benchmark (100% CPU, shards 4–7%), so a
  new shard may not lower the p99, and `/join-shard` closes the write gate
  while it migrates, so the p99 of writes grows for that time] → known drawback in
  ADR-0014. Task 5.1 checks whether the p99 falls after the shard joins.
- [A deploy updates every ECS service, and CloudFormation sets `DesiredCount`
  from the template, so it stops the shards above the minimum that were
  added] → accepted in ADR-0014. The alarm does not fire again while it stays in
  ALARM, so the agent proposes the shard again. Task 5.2 checks it.
- [An alarm action runs once, at the change to ALARM] → a second shard is
  added only after the cooldown and a new change to ALARM, or by the agent
  (ADR-0014, Known drawbacks).
