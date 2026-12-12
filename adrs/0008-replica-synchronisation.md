# ADR-0008: Replica synchronisation

- **Milestone:** M3 — Adding durability with replication

## Glossary

- **Leader / follower:** the leader of a shard takes the writes. The
  followers copy its log.
- **Offset:** the number of a log entry. A replica with a greater offset has
  all the entries of a replica with a smaller one.
- **Long polling:** a request that the server holds open until it has
  something to answer, so a follower gets a new entry at once without asking
  again and again.
- **Quorum (N, W, R):** N replicas, W of them must have a write, R of them
  are asked on a read. R + W > N makes a read meet the latest write.
- **Snapshot:** a copy of the whole data of a shard at one offset. It replaces
  the log entries before that offset.
- **CP:** in a network split the system stays consistent and refuses requests
  instead of answering with stale data.
- **Raft:** a protocol that elects a leader and replicates a log. We do not
  use it now.

## Context

Each shard has one leader and two followers. The leader receives the writes
and keeps them in its own log file. We must decide how the log entries reach
the followers, how the nodes and the coordinator find each other, and how
many replicas take part in a write and a read.

## Diagrams

### Overview

<img src="images/0008-replication-overview.svg" alt="Replication of one shard with log files" width="600">

### Write

Follower 1 has a request waiting at the leader since it had nothing new
(long polling).

```mermaid
sequenceDiagram
    participant C as Client
    participant Co as Coordinator
    participant L as Leader
    participant F1 as Follower 1
    participant F2 as Follower 2
    F1->>L: after offset 4 (waits)
    F2->>L: after offset 4 (waits)
    C->>Co: put k=A
    Co->>L: put k=A
    L->>L: append entry 5, apply
    L-->>F1: entry 5
    L-->>F2: entry 5
    F1->>F1: append entry 5, apply
    F1->>L: after offset 5 (waits)
    Note over L,F1: the request says F1 has entry 5: 2 replicas have it (W = 2)
    L-->>Co: ok
    Co-->>C: ok
    F2->>F2: append entry 5, apply
    F2->>L: after offset 5 (waits)
```

If W replicas do not have the entry before the timeout, the leader answers
with an error. The entry stays in its log.

### Read while a follower is behind

Follower 2 does not have `delete k` (entry 6) yet, but it is still in the
follower list of the coordinator.

```mermaid
sequenceDiagram
    participant Co as Coordinator
    participant F1 as Follower 1
    participant F2 as Follower 2
    Co->>F1: get k
    Co->>F2: get k
    F1-->>Co: not found, offset 6
    F2-->>Co: k=A, offset 5
    Note over Co: offset 6 is greater, so the answer is "not found"
```

### Catch-up

Follower 2 restarted. It has entries up to 5, the leader has 6. The same
request serves a restart, a new follower, and a leader that lost its list.

```mermaid
sequenceDiagram
    participant L as Leader
    participant F2 as Follower 2
    F2->>L: after offset 5
    L-->>F2: entry 6, delete k
    F2->>F2: append entry 6, apply
    F2->>L: after offset 6 (waits)
```

## Decision

**Pull with long polling** (option 2) with a **static leader**. The
**leader tracks its followers** from their requests and **reports them to
the coordinator**.

A follower knows its own offset, so it asks for the entries after it. Its
next request is also the acknowledgement of the previous entries. The leader
has no task, retry, or registration protocol for each follower, and it
needs no repair after a restart: the followers come back with their offsets.
The coordinator already handles every client request, so it does not also
manage the replicas.

The leader is fixed by configuration. We do not elect a new leader,
because election is hard to implement correctly. Later we can change to a
dynamic (elected) leader, and then use the Raft protocol.

### Quorum

**N = 3, W = 2, R = 2.**

- N is the number of replicas of a shard: one leader and two followers.
- W is the number of replicas, the leader included, that must have a write
  before it succeeds.
- R is the number of replicas a read asks. The answer of the replica with
  the greatest offset wins.

R + W > N, so a read asks at least one replica that has the latest
successful write. Both writes and reads work with one replica down.

### Consistency

The system is **CP**: when the network splits, the side without a quorum
rejects writes and reads. Reads are linearizable: once a read returns a
record, no later read returns an older one.

### Versions

Each replica answers a read with the record, or "not found", and the offset
of its last applied entry. There is one leader and the log has no gaps, so
a replica with a greater offset has all that a replica with a smaller offset
has. We do not keep tombstones.

This works only if:

- The offset is the number of the entry. It does not start again after a
  snapshot, and a snapshot stores its offset.
- The leader does not lose log entries that it already sent to a follower,
  for example, because it sent them before `fsync`. Otherwise it gives the
  same numbers to other entries, and comparing offsets gives wrong answers.

### Read repair

A replica applies an entry before it is on W replicas, so a read can see a
write that is not confirmed yet. The coordinator returns a record only when
it is confirmed:

- If both replicas answer the same record, the coordinator returns it. The
  smaller offset is on both replicas, so that record is confirmed.
- If the records differ, the coordinator asks the leader to wait until the
  greater offset is on two replicas, and then returns the newer record. If
  the leader does not answer before a timeout, the read fails.

### Membership

- The hash ring is built from shard names (for example `shard-1`), not from
  addresses, so a new node address does not move keys. The coordinator keeps
  the leader and follower addresses of each shard name.
- A follower gets the leader address from configuration and starts to send
  requests with its own address. It does not register.
- The leader keeps in memory, for each follower address, the offset from the
  last request and its time. It accepts at most two followers. Their
  addresses can change.
- The leader removes a follower that sends no request for longer than a
  timeout. A leader restart empties the list, and the running followers fill
  it again with their next requests.
- On each change, the leader sends the full follower list to the
  coordinator, and repeats until the coordinator accepts it. The
  coordinator saves the list.
- A new follower is added to that list only after it has caught up with the
  leader. Reads from a replica that has not caught up can break the
  R + W > N guarantee.
- The leader counts for W only the followers that the coordinator has
  accepted in its list. Otherwise a write can be confirmed by a follower
  that reads do not ask.

### Replication

- A request says which offset the follower has. The leader answers with the
  entries after it. If there are none, it holds the request until there are
  some or a time passes, and then answers with no entries. The follower
  sends the next request at once. So the request also works as a heartbeat.
- A follower that gets no answer for longer than a timeout assumes the
  leader is down and keeps sending requests.
- The follower writes the entries to its log, applies them, and only then
  sends the next request. That request is the acknowledgement.
- If the leader no longer has the entries after that offset, it sends the
  snapshot first.
- A replica applies an entry as soon as it is in its log.

### Leader with an empty disk

The leader disk is lost when its task is replaced. A confirmed write is
then on at least one follower, but the leader does not know which one.

- A leader that starts with no snapshot and no log entries rejects writes
  until it has a request from both followers.
- The follower with the greater offset has all the entries of the other.
  The leader gets the snapshot and the entries from it, in the same way a
  follower gets them from the leader.
- Only then the leader accepts writes. Its offsets continue after the last
  entry of that follower.
- A follower that sends an offset greater than the leader has is a sign of
  the same case. The leader stops accepting writes and catches up first.

### Writes

The leader always appends a write to its log first, even if too few
followers are available. It answers success after W replicas have the
entry, and an error after a timeout. The entry stays in the log, and the
followers get it later.

## Considered options

### How entries reach the followers

| Option | Pros | Cons |
|---|---|---|
| **Option 1: Push**<br>The leader sends new entries to the followers. | • A write is sent at once. | • The leader needs a task with retries for each follower.<br>• After a leader restart it does not know the offsets, and needs a heartbeat and a repair step.<br>• Registration and removal of followers need a protocol. |
| **Option 2: Pull with long polling**<br>A follower asks the leader for the entries after its last offset. The leader holds the request until there is something to send. | • A follower knows its own position, so one request covers normal work, restart, and a new follower.<br>• The request is also the heartbeat and the acknowledgement. | • The leader learns that a follower has an entry only from its next request.<br>• The leader keeps held requests open. |

### How many followers a leader with an empty disk waits for

| Option | Pros | Cons |
|---|---|---|
| **Both** | • The leader sees every confirmed write. | • If a follower is also down, the shard rejects writes. |
| **One** | • Writes return sooner. | • If that follower is behind, the leader gives used offsets to new entries, and confirmed writes are lost. |

### Who manages the followers

| Option | Pros | Cons |
|---|---|---|
| **Coordinator, with leases**<br>Followers register with the coordinator again and again. The coordinator removes a follower that stops. | • The whole topology is in one place. | • More work for the coordinator.<br>• A second liveness check next to the requests to the leader. |
| **Leader, from the requests of followers** | • The leader already gets a request from every follower and keeps the offsets. | • The coordinator needs the list too, so the leader must send it. |

### How the coordinator learns the followers

| Option | Pros | Cons |
|---|---|---|
| **The leader reports changes** | • The coordinator works only when something changes.<br>• If the leader is down, the coordinator still has the last list. | • The leader must repeat a report that failed. |
| **The coordinator polls the leader** | • Nothing special is needed after a coordinator restart. | • Constant work for the coordinator. |
| **Reads go through the leader** | • The coordinator does not need to know the followers. | • The leader is a bottleneck for reads.<br>• Without the leader the shard cannot be read. |

### How a read picks the newest answer

| Option | Pros | Cons |
|---|---|---|
| **Offset of the replica** | • One number per replica.<br>• A delete removes the row. Nothing to clean up later. | • Works only with one leader and a log without gaps. With an elected leader the offset alone is not enough. |
| **Tombstone**<br>A delete keeps the key with a "deleted" mark and a version. | • Versions are compared per key, so it also works when a replica has gaps. | • Deleted keys take memory.<br>• Old tombstones must be removed. If this happens before all replicas have the delete, the record comes back.<br>• Every record also needs a version. |

### When a replica applies an entry

| Option | Pros | Cons |
|---|---|---|
| **At once** | • The log and the data always match. | • A write that is not yet on W replicas can be read, and the next read may not see it. |
| **Only after the write is committed** | • A write that is not committed is never visible. | • A follower learns that a write is committed later than it acknowledges it, so quorum reads need extra logic. |

### How a read avoids an unconfirmed write

| Option | Pros | Cons |
|---|---|---|
| **Read repair through the leader**<br>The coordinator asks the leader to wait until the newer offset is on two replicas. | • Replicas still apply entries at once.<br>• A read waits only when the two answers differ. | • While the leader is down, a read with different answers fails. |
| **Apply only after the write is committed** | • A replica never shows an unconfirmed write. | • A follower learns that a write is committed later than it acknowledges it, so quorum reads need extra logic. |
| **Write the newer record to the replica that is behind** | • The classic read repair. The leader is not needed. | • A follower takes entries only from the log of the leader. A record written past the log breaks the offsets. |

### Values of W and R (N = 3)

| Option | Pros | Cons |
|---|---|---|
| **W = 1, R = 3** | • A fast write: only the leader disk. | • A write is lost if the leader disk is lost before replication.<br>• A read needs all three replicas. |
| **W = 2, R = 2** | • Writes and reads work with one replica down.<br>• The leader waits only for the faster follower. | • A write waits for one follower. |
| **W = 3, R = 1** | • A cheap read. | • One dead follower stops writes.<br>• The slowest follower sets the write latency. |

### Number of replicas

| Option | Pros | Cons |
|---|---|---|
| **Exactly three** | • W and R are constant. | • We cannot add replicas to serve more reads. |
| **Any number, W and R are a majority** | • Replicas can be added. | • The leader and the coordinator must see the same members. The list of the coordinator can be behind. |
| **Three voting replicas and extra read-only ones** | • Reads scale, and the quorum does not change. | • Two kinds of followers and more code.<br>• A read from a read-only replica can return old data. |

## Consequences

- A write waits for the next request of a follower.
- While the leader of a shard is down, the shard rejects writes, and its
  followers get no new entries.
- A read can return a write for which the client got an error, and later
  reads also return it.
- While the leader of a shard is down, a read fails if the two replicas
  answer different records.
- If only one replica of a shard is up, writes and quorum reads fail.
- A leader that lost its disk accepts writes only after both followers
  are up.
- If all three replicas lose their disks, the shard loses its data.
- Replicas trust each other. A leader that lost its disk sends requests to
  the address a follower gave in its request, and a request with a greater
  offset stops the writes of the leader. Only the coordinator and the
  replicas can reach a replica (security group), so we accept this.
