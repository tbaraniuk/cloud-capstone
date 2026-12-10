## Why

M4 part 1 asks for latency (p50, p95, p99), throughput, and error rate of the
coordinator and the shards, and ADR-0012 adds replication lag, rows per shard,
and a heartbeat to find a down node. The code has no metrics. M5 scales the
shards on p99, so the numbers must exist first.

## What Changes

- Every node writes metrics to stdout as EMF (Embedded Metric Format) lines.
  The `awslogs` driver already ships stdout to CloudWatch, which turns the
  lines into metrics. No agent, no SDK, no new resource.
- The coordinator and the shards measure each record request: one line with
  its latency and its status (ADR-0012).
- Every node writes one line every 10 seconds with `Heartbeat`, and the shards
  also with `Rows`. A leader adds the replication lag of its followers, in log
  entries.
- A failed write quorum on a leader and a read repair on the coordinator each
  write a line when they happen.
- Metric lines are not log records. They do not go through the logger and do
  not have the fields of `structured-logging`.

Out of scope: the dashboard, the alarms (including the alarm on a missing
heartbeat), the SLO values, and autoscaling. Each of them is a later change.

## Capabilities

### New Capabilities

- `metrics`: which metrics a node writes, their dimensions, and when.

### Modified Capabilities

- `structured-logging` (pending change `add-structured-logging`): its rules
  about the fields of every line apply to log records only.

## Impact

- Code: a new module `src/capstone/observability/metrics.py`, a middleware
  next to `TraceMiddleware`, a periodic task in the `lifespan` of the
  coordinator and the shard, two log points (`QUORUM_FAILED` in `shard.py`,
  read repair in `coordinator.py`), and tests.
- Infrastructure: `iac/app.yaml` gives every shard replica `SHARD_NAME` (only
  leaders have it today).
- Depends on `add-replication` for the lag (followers, offsets).
