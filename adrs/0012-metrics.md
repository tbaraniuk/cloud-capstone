# ADR-0012: Metrics

- **Milestone:** M4 — Monitoring and handling failures

## Glossary

- **EMF (Embedded Metric Format):** a JSON log line with a `_aws` block.
  CloudWatch reads such lines from the logs and turns them into metrics.
- **p50, p95, p99:** the time within which 50%, 95%, and 99% of the requests
  finish. p99 is the slow tail that the average hides.
- **SLI (Service Level Indicator):** a metric that measures what a client of
  the store feels, for example the share of requests that succeed.
- **SLO (Service Level Objective):** a target for an SLI over a period, for
  example "99.9% of requests succeed in 30 days". An SLI is a measurement, an
  SLO is the number we promise it will reach.
- **Read repair:** a read that finds two replicas with different records
  and makes the newer one durable ([ADR-0008](0008-replica-synchronisation.md)).

## Context

M4 asks for latency, throughput, and error rate of the coordinator and the
shards, a dashboard, and alerts. M5 scales the shards on p99. We must decide
how the metrics are collected, which ones we keep, and which of them are SLIs.

## Decision

- **Collection:** option 1 (EMF in the logs). A node writes metric lines to
  stdout like any other log line, and the `awslogs` driver ships them.
- **Metrics:**

| Where | Metric | Why |
|---|---|---|
| Coordinator | requests, errors, latency (p50, p95, p99) | what the client feels |
| Shard | the same for the record requests (`/put`, `/get`, `/exists`, `/delete`), per role | shows whether the delay is in the coordinator or in a shard |
| Leader | replication lag of each follower, in log entries | the dashboard and the alert |
| Shard | number of rows | distribution between shards, and the "before and after" of M5 rebalancing |
| Leader | failed write quorums (504) | replication gets worse before a client sees an error |
| Coordinator | read repairs | replicas returned different records |

- **Node down:** option 1 (heartbeat). Every node (the coordinator and the
  six replicas) writes the metric `Heartbeat` with the value 1 every 10
  seconds, with the dimensions `shard` and `role`. An alarm on each node fires
  when two one-minute periods in a row have no data (missing data counts as
  breaching). The delay of EMF is added, so a failure is detected in about
  2 to 3 minutes.
- **Errors** are the answers with status 5xx. 4xx is not an error of the
  store: a missing record (404) is a normal answer.
- **Lag** is the last offset of the leader minus the last offset the follower
  has acknowledged. The leader already knows it from `/fetch`.
- **Dimensions** are only `shard` and `role`. Operations, keys, and table
  names are not dimensions: each new value would make a new metric, and a
  percentile can not be added up from separate metrics.
- **SLIs:** the share of coordinator requests that are not errors
  (availability), and the p99 latency of the coordinator. Only these two are
  SLIs, see the table below. The values of the SLOs are in [ADR-0013](0013-slo.md).

### Which metric is an SLI

A metric is an SLI only if a client of the store feels it. The coordinator
is the only part a client talks to, so only its metrics can be SLIs. Every
other metric explains a problem or drives an action, and the SLO does not
promise it.

| Metric | SLI | Why |
|---|---|---|
| Coordinator `Errors` / `Requests` | **yes** (availability) | a client gets an error exactly when this is above zero |
| Coordinator `Latency` p99 | **yes** (latency) | a client waits exactly this long; p50 and p95 are on the dashboard but p99 is the one that is promised |
| Coordinator `Requests` per second | no | load, not quality; it is the cause of a slow answer, not a symptom |
| Shard `Requests`, `Errors`, `Latency` | no | a client does not see a shard; they find where a delay is, and p99 of a shard is the signal for scaling in M5 |
| `Heartbeat` | no | one node down does not fail a request, because W = 2 and R = 2 tolerate one replica; it is an alarm, not a promise |
| `ReplicationLag` | no | a client never reads a stale record (reads are linearizable); the lag hurts only as a slower read (an extra round to the leader) or a 504 on a write, and both are already in `Latency` and `Errors` |
| `QuorumFailures` | no | the client sees it as a 504, so `Errors` already counts it; this metric says why |
| `ReadRepairs` | no | a repaired read is a correct answer; it signals that replicas diverged |
| `Rows` | no | capacity and balance between shards |

## Consequences

- CloudWatch shows an EMF metric about a minute after the request. An alert
  can not fire faster than that.
- A node that is down writes nothing, so it is found by the missing
  heartbeat and not by a value. The alarm can not tell a dead process from a
  node that runs but can not reach CloudWatch.
- The heartbeat comes from the process itself. A stuck event loop stops it, but
  a node that runs and can not talk to the other nodes still sends it.
- The latency of reads and writes is one metric, so a p99 mixes them. A write
  waits for a quorum and a read does not, and the metric does not say which of
  them is slow.
- The SLIs are computed from the metrics of the coordinator itself. If the
  coordinator is down, no request is measured, so the availability SLI has no
  data and does not drop to zero. Only the missing `Heartbeat` of the
  coordinator shows this failure.
- The lag in entries does not say how old the missing data is. An alert in
  seconds, as the milestone words it, needs a time in the log entries.

## Considered options

### How the metrics are collected

1. EMF lines in the logs.
2. A Prometheus `/metrics` endpoint.
3. `PutMetricData` calls from the code.

**Option 1** needs no new resource. The logs are already JSON and already in
CloudWatch ([structured logging](../openspec/changes/add-structured-logging/proposal.md)), and CloudWatch gives percentiles, a dashboard, alarms, and a metric
for Application Auto Scaling.

**Option 2** is the common standard, but it needs a Prometheus server as a
task. ECS can not scale on a Prometheus metric without an adapter.

**Option 3** gives the same metrics as option 1, but needs the AWS SDK, a
permission in the task role, and a network call from the code (or a buffer).

### How a down node is found

1. A heartbeat metric and an alarm on missing data.
2. The ECS metric `RunningTaskCount` (needs Container Insights).
3. Events that the nodes already write: `follower_expired` and `fetch_failed`.

**Option 1** catches a stopped task and a stuck process, and is the same for
all seven nodes. It is slow, because of the delay of EMF.

**Option 2** needs no code, but Container Insights costs extra, and it sees
only a stopped task: a container that is alive and stuck looks healthy.

**Option 3** is fast (a leader removes a silent follower after 15 seconds),
but nobody watches the coordinator, and a leader is seen only by its
followers. It says that a link broke, not which node failed.

### How the lag is measured

1. Log entries.
2. Seconds.

**Option 1** is exact and needs nothing new.

**Option 2** is what the milestone asks for. The log keeps no time per entry,
so it needs a new field in the entry format
([ADR-0009](0009-log-structure.md)), or an estimate.
