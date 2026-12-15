## Why

M5 asks for an automatic policy: add a shard when the p99 latency is above the
threshold, remove one when it stays below for N minutes. The shards are written
by hand in `iac/app.yaml`, so nothing can add one at run time.
[ADR-0014](../../../adrs/0014-autoscaling-mechanism.md) chose two CloudWatch
alarms that send messages to the SNS topic, and the executor that subscribes to
it and starts or stops the shard. The ops agent is a second path to the same
executor. Application Auto Scaling with a custom resource was built first and
removed.

## What Changes

- `iac/app.yaml`: the shards come from a parameter `ShardIds` that lists all
  shards up to the maximum (for example `1,2,3`). A loop (`Fn::ForEach`) makes
  the three replica stacks of each shard from `iac/replica.yaml`. The
  hand-written shard-1 and shard-2 stacks go away. `iac/replica.yaml` gets a
  parameter for the desired count of its service: the shards up to the
  minimum get 1, the others get 0 and run no tasks.
- The coordinator gets an endpoint that reports the shards that have joined
  the ring.
- A new template `iac/autoscaling.yaml`: the executor function, its role and
  its security group. The executor sets the desired count of the next shard
  from 0 to 1 ([add-ops-agent](../add-ops-agent/proposal.md) section 3).
- `iac/monitoring.yaml`: the quiet alarm `capstone-coordinator-p99-quiet` next
  to the p99 alarm; both already send to `AlarmTopic`. `QuietMinutes` and
  `QuietP99Ms` are set once in `iac/root.yaml`.
- `iac/autoscaling.yaml`: the subscription of the executor to the topic and the
  permission for `sns.amazonaws.com`. `executor_handler` reads the SNS message
  of an alarm: ALARM of the p99 alarm is `add_shard`, ALARM of the quiet alarm
  is `remove_shard`, anything else is ignored.

Out of scope: the ops agent, a scaling policy of AWS. The removal of a shard
(moving the keys first) is in `add-ops-agent`.

## Capabilities

### New Capabilities

- `autoscaling`: how a new shard is created and how it joins the ring.

### Modified Capabilities

None.

## Impact

- Infrastructure: `iac/app.yaml`, `iac/root.yaml`, `iac/monitoring.yaml`, new `iac/autoscaling.yaml`.
- Code: the coordinator (the endpoint for joined shards) and the executor in
  `scaling.py` (the button and the SNS message).
- Depends on `add-dashboard-alerts` (the p99 alarm that the agent reads) and
  `add-replication` (the replica stack and the join of a new leader).
