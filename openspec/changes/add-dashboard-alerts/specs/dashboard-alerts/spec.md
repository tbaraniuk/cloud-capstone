## Purpose

Lets an operator see the health, load, latency, and replication of the store
on one dashboard, and be told when a node, the latency, or the replication
fails.

## ADDED Requirements

### Requirement: Dashboard
A CloudWatch dashboard `capstone` SHALL show: the `Heartbeat` of every node,
the `Requests` and the error rate of the coordinator, the p50, p95, and p99 of
the coordinator latency, the `ReplicationLag` of each shard, and the `Rows` of
each shard. A node that is added later SHALL appear without a change of the
dashboard.

#### Scenario: New node
- **WHEN** a node that is not in any template starts and writes `Heartbeat`
- **THEN** it appears in the cluster health widget

### Requirement: Node down alarm
For each node there SHALL be an alarm that fires when `Heartbeat` has no data
in two one-minute periods in a row. Missing data SHALL count as breaching.

#### Scenario: Stopped node
- **WHEN** a node is stopped for two minutes
- **THEN** its alarm goes to `ALARM`

#### Scenario: Idle node
- **WHEN** a node runs and gets no requests
- **THEN** its alarm stays `OK`, because the heartbeat does not depend on requests

### Requirement: High latency alarm
An alarm SHALL fire when the p99 `Latency` of the coordinator is above a
threshold, for a number of periods in a row. The threshold and the periods
SHALL be parameters of the template.

#### Scenario: Slow coordinator
- **WHEN** the p99 latency of the coordinator stays above the threshold for the set periods
- **THEN** the alarm goes to `ALARM`

### Requirement: Replication lag alarm
For each shard there SHALL be an alarm that fires when `ReplicationLag` is
above a threshold in log entries, for a number of periods in a row. The
threshold and the periods SHALL be parameters.

#### Scenario: Follower far behind
- **WHEN** a follower is behind the leader by more than the threshold for the set periods
- **THEN** the alarm of that shard goes to `ALARM`

### Requirement: Alarms notify one topic
Every alarm SHALL publish its change to `ALARM` to one SNS topic. The template
SHALL NOT create a subscription.

#### Scenario: Alarm fires
- **WHEN** any alarm goes to `ALARM`
- **THEN** a message is published to the topic
