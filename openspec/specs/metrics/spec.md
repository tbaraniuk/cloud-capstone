# metrics Specification

## Purpose

Lets the operator and the autoscaling see how fast, how busy, how healthy, and
how replicated the store is, from the logs that CloudWatch already reads.

## Requirements

### Requirement: Metrics are EMF lines on stdout
A node SHALL write each metric as one line of JSON on stdout in the CloudWatch
Embedded Metric Format, in the namespace `Capstone`. A metric line SHALL NOT be
written through the logger.

#### Scenario: A line is a valid EMF object
- **WHEN** a node writes a metric line
- **THEN** it is one JSON object with `_aws.Timestamp`, a `CloudWatchMetrics` entry with `Namespace`, `Dimensions`, and `Metrics`, and every metric and dimension name is also a root member

### Requirement: Record requests are measured
The coordinator SHALL measure `create`, `read`, `exists`, and `delete`, and a
shard SHALL measure `put`, `get`, `exists`, and `delete`. For each such request
the node SHALL write one line with `Requests` (1), `Errors` (1 when the
response status is 500 or more, otherwise 0), and `Latency` in milliseconds,
with the dimensions `role` and `shard`. A request
that ends with an unhandled exception SHALL count as status 500.

#### Scenario: Successful request
- **WHEN** the coordinator answers `/read` with status 200
- **THEN** it writes `Requests` 1, `Errors` 0, and its latency, with `role` `coordinator` and `shard` `-`

#### Scenario: Missing record is not an error
- **WHEN** the coordinator answers `/read` with status 404
- **THEN** `Errors` is 0

#### Scenario: Server error
- **WHEN** the coordinator answers `/create` with status 503, or a shard fails with an exception
- **THEN** `Errors` is 1

### Requirement: Other requests are not measured
A node SHALL NOT write request metrics for `/fetch`, `/health`, `/ready`,
`/version`, or any other path that is not one of the record operations.

#### Scenario: Held fetch
- **WHEN** a leader holds a `/fetch` request for several seconds
- **THEN** no `Latency` line is written for it

#### Scenario: Probe
- **WHEN** a node answers `/health`
- **THEN** no request metric is written

### Requirement: Heartbeat
Every node, the coordinator and each replica, SHALL write a line with
`Heartbeat` equal to 1 every 10 seconds, with the dimensions `role` and `shard`
(`-` on the coordinator), whether or not it gets requests.

#### Scenario: Idle node
- **WHEN** a node gets no request for a minute
- **THEN** it still writes a `Heartbeat` line about every 10 seconds

### Requirement: Rows per shard
Every replica SHALL write `Rows`, the number of rows it holds, in its
periodic line.

#### Scenario: Rows
- **WHEN** a replica holds 12 rows
- **THEN** its next periodic line has `Rows` equal to 12

### Requirement: Replication lag
A leader SHALL write `ReplicationLag` in its periodic line: the last offset of
the leader minus the last offset a follower has acknowledged, in log entries.
With two followers it SHALL be the greater of the two lags.

#### Scenario: Follower behind
- **WHEN** the leader is at offset 20 and its slowest follower has acknowledged offset 17
- **THEN** `ReplicationLag` is 3

#### Scenario: Two followers
- **WHEN** the leader is at offset 20 and its followers have acknowledged offsets 19 and 14
- **THEN** `ReplicationLag` is 6

#### Scenario: No follower known
- **WHEN** a leader has not yet heard from any follower
- **THEN** it does not write `ReplicationLag`

### Requirement: Quorum failures and read repairs
A leader SHALL write `QuorumFailures` (1) when a write does not reach two
replicas in time, and the coordinator SHALL write `ReadRepairs` (1) when it
repairs a read.

#### Scenario: Write without quorum
- **WHEN** a write on a leader times out because no follower acknowledged it
- **THEN** the leader writes `QuorumFailures` 1

#### Scenario: Read repair
- **WHEN** two replicas return different records and the coordinator returns the newer one after it is on two replicas
- **THEN** the coordinator writes `ReadRepairs` 1

### Requirement: Cache hits and misses
When the cache is on, the coordinator SHALL write `CacheHits` (1, `Count`) for
a `/read` or `/exists` call answered from the cache, and `CacheMisses` (1,
`Count`) for one that went to the shards, with the dimensions `role` and
`shard`. When the cache is off, it SHALL write neither.

#### Scenario: Hit
- **WHEN** the coordinator answers a read from the cache
- **THEN** it writes `CacheHits` 1

#### Scenario: Miss
- **WHEN** the coordinator reads from the shards because the cache has no entry
- **THEN** it writes `CacheMisses` 1

#### Scenario: Cache off
- **WHEN** `CACHE_TTL_SECONDS` is 0 and a client reads a key
- **THEN** no cache metric is written
