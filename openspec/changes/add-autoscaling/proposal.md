## Why

M5 asks for a scaling policy that adds a shard when the p99 latency is above
the threshold. The shards are written by hand in `iac/app.yaml`, so nothing
can add one at run time. [ADR-0014](../../../adrs/0014-autoscaling-mechanism.md)
chose Application Auto Scaling with a custom resource. The scaling policy is
the action of the p99 alarm of the coordinator.

## What Changes

- `iac/app.yaml`: the shards come from a parameter `ShardIds` that lists all
  shards up to the maximum (for example `1,2,3`). A loop (`Fn::ForEach`) makes
  the three replica stacks of each shard from `iac/replica.yaml`. The
  hand-written shard-1 and shard-2 stacks go away. `iac/replica.yaml` gets a
  parameter for the desired count of its service: the shards up to the
  minimum get 1, the others get 0 and run no tasks.
- A scaling endpoint: an API Gateway REST API with SigV4, with `GET` and
  `PATCH` on `/scalableTargetDimensions/{id}`. `PATCH` sets the desired count
  of the three services of the next shard from 0 to 1.
- The coordinator gets an endpoint that reports the shards that have joined
  the ring. `GET` uses it for `actualCapacity`.
- A new template `iac/autoscaling.yaml`: the scalable target (minimum and
  maximum number of shards), the scaling policy on the p99 alarm, and the
  endpoint.
- `iac/monitoring.yaml`: the p99 alarm gets the scaling policy as an action,
  next to the SNS topic.

Out of scope: scale in (a shard that stops serves no keys, so the keys must
move first; this belongs to the rebalancing work), the ops agent.

## Capabilities

### New Capabilities

- `autoscaling`: the contract of the scaling endpoint, how a new shard is
  created, and when scaling stops.

### Modified Capabilities

None.

## Impact

- Infrastructure: `iac/app.yaml`, `iac/root.yaml`, `iac/monitoring.yaml`, new
  `iac/autoscaling.yaml`.
- Code: the coordinator (the endpoint for joined shards) and the code behind
  `PATCH`.
- Depends on `add-dashboard-alerts` (the p99 alarm) and `add-replication`
  (the replica stack and the join of a new leader).
