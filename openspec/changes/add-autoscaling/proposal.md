## Why

M5 asks for scaling that adds a shard when the p99 latency is above the
threshold. The shards are written by hand in `iac/app.yaml`, so nothing can add
one at run time. [ADR-0014](../../../adrs/0014-autoscaling-mechanism.md) chose
the ops agent to propose a shard, the user to approve it, and the executor to
start it. Application Auto Scaling with a custom resource was built first and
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

Out of scope: scale in (a shard that stops serves no keys, so the keys must
move first; this belongs to the rebalancing work), the ops agent, a scaling
policy of AWS.

## Capabilities

### New Capabilities

- `autoscaling`: how a new shard is created and how it joins the ring.

### Modified Capabilities

None.

## Impact

- Infrastructure: `iac/app.yaml`, `iac/root.yaml`, new `iac/autoscaling.yaml`.
- Code: the coordinator (the endpoint for joined shards) and the executor in
  `scaling.py`.
- Depends on `add-dashboard-alerts` (the p99 alarm that the agent reads) and
  `add-replication` (the replica stack and the join of a new leader).
