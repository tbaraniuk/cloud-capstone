## Why

M4 part 1 asks for a dashboard (cluster health, replication lag, shard
distribution) and alerts for a down node, high latency (p99), and replication
lag. `add-metrics` writes the metrics (ADR-0012), but nothing reads them yet.

## What Changes

- A CloudWatch dashboard `capstone`: cluster health, load and errors, latency
  of the coordinator (p50, p95, p99), replication lag, rows per shard.
- Alarms: a node does not send `Heartbeat`, the p99 latency of the
  coordinator is above a threshold, the replication lag of a shard is above a
  threshold.
- One SNS (Simple Notification Service) topic that every alarm publishes to
  when it fires. Nobody subscribes by default.
- A new template `iac/monitoring.yaml`, a third child of `iac/root.yaml`.

Out of scope: the values of the SLO, autoscaling, the ops agent, the incident
workflow, and a subscription to the topic (an email address, Slack).

## Capabilities

### New Capabilities

- `dashboard-alerts`: what the dashboard shows and when each alarm fires.

### Modified Capabilities

None.

## Impact

- Infrastructure: `iac/monitoring.yaml`, `iac/root.yaml`.
- Depends on `add-metrics`. The node alarms depend on the names of the
  replicas that `add-replication` deploys.
