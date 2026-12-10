> **Draft.** Not ready to apply: see design.md, Open Questions.

## Why

M3 tasks 1–4 ask for 3+ replicas per shard, a replicated log, balanced reads
from the replicas, and quorum reads. A shard today is one process that keeps
its rows in memory, so a restart loses them.

## What Changes

- Each shard becomes one static leader and two followers (ADR-0008). The
  followers pull the log from the leader.
- A write succeeds when two replicas have it (W = 2). A read asks two
  replicas (R = 2). If their records differ, the newer one is returned only
  after it is on two replicas (read repair).
- Each replica keeps its log and snapshot on the ephemeral storage of its
  Fargate task (ADR-0009) and resyncs only what it missed after a restart. A
  replaced task starts with an empty disk and catches up from the leader.
- The coordinator sends writes to the leader and spreads the reads over the
  three replicas.
- **BREAKING**: the hash ring is built from shard names, and
  `/register-shard` takes a shard name, the leader address, and the follower
  addresses.
- The app stack runs six shard tasks (one ECS service each) instead of two.

Out of scope: leader election, CRC in log entries, anti-entropy (task 5), the
Locust benchmark run (task 6).

## Capabilities

### New Capabilities

- `shard-replication`: followers of a leader, log replication, writes, and
  recovery of a replica.
- `quorum-reads`: how a record is read from the replicas of a shard.

### Modified Capabilities

These are introduced by the pending changes `add-sharded-coordinator` and
`add-app-stack`; `openspec/specs/` is still empty.

- `shard-membership`: a shard is a named replica set, reported by its leader.
- `record-routing`: failure behaviour with replicas.
- `app-stack`: three replicas per shard.

## Impact

- Code: `shard.py`, `coordinator.py`, `ring.py` input, new log and
  replication code, tests.
- Infrastructure: `iac/app.yaml` (six shard services, security group rules between
  replicas).
- Cost and Fargate task limits: eight tasks.
- Depends on `add-sharded-coordinator` and `add-app-stack`. The M2 baseline
  (`add-benchmark`) must be measured on the code from before this change.
