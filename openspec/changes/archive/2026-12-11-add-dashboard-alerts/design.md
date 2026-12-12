## Context

See proposal.md - Why, and ADR-0012 for the metrics and the heartbeat. The
metrics are in the namespace `Capstone`. All metrics have the dimensions `role` and
`shard`: the request metrics, `Heartbeat`, `Rows`, `ReplicationLag`, and the
events `QuorumFailures` and `ReadRepairs`. The coordinator has `role` `coordinator` and `shard` `-`. The
nodes already write to the log group `/capstone/app`, so CloudWatch makes the
metrics from the logs and no agent or permission is needed.

## Goals / Non-Goals

**Goals:** a dashboard and three kinds of alarms as IaC, with thresholds as
parameters.

**Non-Goals:** the SLO values, a subscriber to the topic, autoscaling policies,
the ops agent.

## Decisions

- **A separate child stack `monitoring.yaml`,** as ADR-0002 splits the layers.
  It only needs the names of the nodes, so it can be deployed and deleted
  without touching the app stack. *Alternative:* resources in `app.yaml`,
  which is already long.
- **The dashboard finds nodes with `SEARCH`.** A widget such as
  `SEARCH('{Capstone,role,shard} MetricName="Heartbeat"', 'Sum', 60)` shows
  every node that exists, so the dashboard does not change when replicas are
  added. *Alternative:* a fixed list of metrics per node.
- **Alarms are explicit, one per node.** An alarm can not use `SEARCH`. A node
  alarm is `Heartbeat` with `Sum` below 1 over a period of 60 seconds, for 2
  periods in a row, and missing data counts as breaching (ADR-0012).
- **Thresholds are template parameters** with defaults: the p99 latency in
  milliseconds, the lag in log entries, and the periods. The lag is in entries
  because ADR-0012 measures it so.
- **One SNS topic,** every alarm sends `ALARM` to it. The topic has no
  subscription, so a deploy needs no address and sends nothing to anyone.
  EventBridge and the ops agent of M5 can read the same alarm events later.
- **Dashboard widgets:**

  | Widget | Metrics |
  |---|---|
  | Cluster health | `Heartbeat` of every node |
  | Load | `Requests` of the coordinator |
  | Errors | `Errors` over `Requests` of the coordinator |
  | Latency | `Latency` p50, p95, p99 of the coordinator |
  | Replication lag | `ReplicationLag` per shard |
  | Shard distribution | `Rows` per shard |
  | Replication events | `QuorumFailures`, `ReadRepairs` |

- **Node alarms only for the nodes that run now:** the coordinator and the
  shards of the app stack. The replicas come with the deploy of
  `add-replication`, and the change that deploys them adds their alarms.
  *Alternative:* alarms for the target topology now, which fire at once for
  nodes that do not exist.
- **Thresholds.** The p99 threshold (500 ms) and the periods (3) are the SLO
  of ADR-0013. The lag threshold is an early warning outside the SLO.

## Risks / Trade-offs

- [Alarm on missing data fires on a node that was never started, or is
  scaled in] → The alarm exists only for a node that the app stack runs; the
  names are a parameter.
- [CloudWatch needs about a minute before an EMF metric is visible] → Accepted
  in ADR-0012; the alarm periods already include it.
