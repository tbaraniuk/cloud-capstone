> **Draft.** Resolve the Open Questions before applying.

## Context

See proposal.md - Why. ADR-0008 fixes the static leader, pull with long polling, N = 3, W = 2,
R = 2, offset as the version, and membership through the leader. ADR-0009
fixes the log, `fsync`, segments, snapshot, and ordering.

## Goals / Non-Goals

**Goals:** meet the specs of this change with code that can be explained
without notes.

**Non-Goals:** leader election, changing the number of replicas, group commit,
CRC, anti-entropy, benchmark.

## Decisions

The decisions and their alternatives are in ADR-0008 and ADR-0009. Below is
only what the code needs on top of them.

- One shard program for both roles. Configuration gives the shard name, the
  role, the own address, and, for a follower, the leader address.
- Requests are HTTP with JSON (ADR-0005):

| From → to | Path | Content |
|---|---|---|
| follower → leader | `/fetch` | follower address, last offset; answer: the last offset of the leader and the entries after the offset of the follower, held until there are some or a time passes (empty: heartbeat), or "snapshot needed" |
| follower → leader | `/snapshot` | answer: all rows and the offset |
| leader → follower | `/fetch`, `/snapshot` | the same, when the leader has an empty disk; the follower answers at once and does not hold the request |
| leader → coordinator | `/register-shard` | name, leader address, follower list; the coordinator stores it and answers at once |
| leader → coordinator | `/join-shard` | name; the coordinator migrates the rows and answers after the migration |
| coordinator → leader | `/commit` | offset; answer when the offset is on two replicas, or an error after a timeout |

- `/get` and `/exists` of a replica answer 200 also when the record is
  missing, because "not found" carries an offset.
- Migration calls `/scan`, `/put`, and `/delete` on leaders only.
- Provisional timeouts (open question 1): the coordinator request 10 s, a
  write and `/commit` 5 s, a held request 5 s, follower removal 15 s.
- The shard runs with one worker process (ADR-0009, Ordering).

### Registration: report first, then join

The leader sends the report (a caught-up follower list) first, and the join
request separately. The coordinator accepts the list before any migration, so
the migration writes to the new leader can reach W = 2. A leader that has not
had a list accepted counts no follower. The join is repeated until it
succeeds, and the migration is repeated from its first step.

*Alternative:* the report answered at once, and the coordinator starts the
migration itself. The leader then thinks it is registered when the migration
has failed, so the coordinator has to repeat it.

### Read balancing: round-robin

For each shard the coordinator takes the pairs of its listed replicas in
turn. To be revisited later.

*Alternative:* two random replicas. No state, but even only on average.

### A replica does not answer a read: ask the third

If one of the two asked replicas does not answer, the coordinator asks the
third one.

*Alternative:* ask all three and use the first two answers. A dead replica
does not slow the read, but every read costs three requests.

### An empty follower does not answer reads

A follower that starts with no snapshot and no log entries creates a marker
file `catching-up`. While the file exists, also after a restart, the follower
answers reads with an error. It deletes the file when its offset equals the
last offset of the leader. The coordinator then asks the third replica.

*Alternatives:* silent after every start (no reads after a restart of all
replicas while the leader is down); do nothing (a read can miss a confirmed
write).

### Replica storage: Fargate ephemeral storage

The log and the snapshot (ADR-0009) are in a directory on the ephemeral
storage of the task. It is lost when the task is replaced (a crash or a
deploy). The new task starts as a replica with an empty disk (ADR-0008).

*Alternatives:* an EFS access point for each replica (the log survives a
replaced task, but `fsync` goes over NFS and a write is slower); a local log
with an archive of closed segments on EFS (a replaced task restores from EFS
and fetches only the tail, but it adds an archive step and a third source at
start). Decided for now: ephemeral storage only.

## Risks / Trade-offs

- [The leader is down] → no writes to the shard until it returns.
- [The leader loses its disk and a follower is also down] → the shard rejects
  writes until that follower returns (ADR-0008).
- [`fsync` blocks the event loop, so held requests and reads wait] → timeouts
  well above the measured `fsync` time.
- [Eight tasks may exceed a Fargate task quota] → check before the template.
- [A deploy replaces all three tasks of a shard at once, because
  `MinimumHealthyPercent` is 0] → the data of the shard is lost.

## Migration Plan

Rows of M2 are in memory only, so there is no data to move: delete the stack
and deploy again. Rollback: deploy the previous image tag and template.

## Open Questions

1. **Timeouts:** hold time of a request, follower removal, silence of the
   leader at a follower, write, read, and `/commit`. The write timeout must be shorter than the coordinator request
   timeout.
2. **Entries per segment** (open in ADR-0009).
