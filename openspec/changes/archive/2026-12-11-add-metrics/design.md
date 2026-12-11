## Context

See proposal.md - Why, and ADR-0012 for the metrics, the dimensions, the
heartbeat, and the choice of EMF. EMF is a JSON line with an `_aws` object at
the root. `_aws` has a `Timestamp` and a `CloudWatchMetrics` list; each entry
names a `Namespace`, `Dimensions` (names of root members), and `Metrics`
(names of numeric root members, with a `Unit`). A metric value is a number or
an array of at most 100 numbers, and a line has at most 100 metrics. There is
no counts array: each value in an array counts once.

## Goals / Non-Goals

**Goals:** the metrics of ADR-0012 on all seven nodes, and a heartbeat that
does not depend on traffic.

**Non-Goals:** the dashboard, alarms, SLO, autoscaling, traces, per-key or
per-table metrics.

## Decisions

- **A separate writer, not the logger.** `metrics.py` writes the line with
  `print(json.dumps(...), flush=True)`. The line needs `_aws` and the metric
  names at the root, and the log formatter allows only `timestamp`, `level`,
  `event`, `details`, `status`, and `trace_id`. *Alternative:* a metric event
  in the formatter with an exception for the root members, which opens the
  fixed schema for one case.
- **What is measured.** Only the record operations: `create`, `read`,
  `exists`, `delete` on the coordinator, and `put`, `get`, `exists`, `delete`
  on a shard. The operation is the path without `/`. `/fetch` is not measured
  because a held request waits up to `HOLD_SECONDS` by design, and it would
  fix p99 of every shard at that value. `/health`, `/ready`, `/version`, and
  the other internal paths are not measured either, so a probe does not change
  the latency or the throughput.
- **Request metrics.** `Requests` (1), `Errors` (1 for a status of 500 or
  more, else 0), and `Latency` (milliseconds), in one line, with the dimensions
  `role` and `shard`. Throughput is the sum of `Requests` per period, and
  the error rate is the sum of `Errors` divided by the sum of `Requests`.
  `Errors` is written also with the value 0, so the ratio has a denominator.
  The operation is not a dimension: a percentile can not be added up from
  separate metrics, so one metric for the whole node gives its p99.
- **An unhandled exception is a 500.** The middleware catches it, records the
  request as 500, and raises it again. Status codes that the app sets itself
  (503, 504) are read from the response start.
- **Middleware is pure ASGI,** like `TraceMiddleware`, for the same reason
  (`BaseHTTPMiddleware` runs the app in another task). It measures from the
  request to the end of the response body.
- **Dimensions.** `role` is `coordinator`, `leader`, or `follower`. `shard` is
  the shard name, and `-` on the coordinator (a dimension value can not be
  empty). A node reads its name from `SHARD_NAME`.
- **The periodic line.** One task per process, started in `lifespan` next to
  the other background tasks, writes every 10 seconds one line with `Heartbeat`
  (1) and, on a shard, `Rows` (the number of rows). On a leader the line also
  has `ReplicationLag`, the greater lag of its two followers.
- **Events.** `QuorumFailures` (1) is written by the leader where it logs
  `QUORUM_FAILED`. `ReadRepairs` (1) is written by the coordinator when it
  repairs a read, because the coordinator does the repair, not the leader.
- **Namespace `Capstone`, units** `Milliseconds` and `Count`.
- **Standard resolution (60 s).** A 10-second period would need high-resolution
  metrics, which cost more, and ADR-0012 already accepts the delay.

- **One line per request.** Each measured request writes its own line, so
  `Latency` is one value and CloudWatch computes exact percentiles. *Alternative:* one line per operation
  every 10 seconds with the latencies of the period. It writes far fewer
  lines, but a metric array holds at most 100 values, so above 10 requests per
  second it needs sampling or buckets and p99 becomes an estimate. Revisit if
  the volume of logs hurts in the M5 benchmark.
- **Lag is the greatest lag of the two followers.** The dimensions `shard` and
  `role` allow one value per leader, and one alarm per shard is enough. The
  metric does not say which follower is behind; the `follower_expired` log
  does. *Alternative:* a dimension with the follower address, which gives one
  metric per follower and a new metric whenever a task gets a new address.
- **Metric lines are not log lines.** The rule of `structured-logging` about the
  fixed fields is worded for log lines, so it does not apply to EMF lines.

## Risks / Trade-offs

- [One line per request: at the rate of the benchmark that is thousands of log
  lines per minute, billed by ingested bytes] → Accepted; measure in the M5
  benchmark.
- [A node with no `SHARD_NAME` would write an empty or wrong dimension] → The
  node refuses to start without it when it has a role.
