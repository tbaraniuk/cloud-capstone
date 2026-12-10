# ADR-0011: Conflict resolution

- **Milestone:** M4 — Monitoring and handling failures

## Glossary

- **LWW (Last-Write-Wins):** of two writes to the same key, the later one
  stays.

## Context

M4 asks for record versions and a conflict resolution strategy, LWW at least.
Each shard has one static leader. The leader gives each write the next
offset, and a follower stores entries only in that order (ADR-0008). We must
decide what the version is and what LWW means here.

## Decision

**Option 1: the offset is the version.** LWW means that the write with the
greater offset stays.

The leader gives the offsets one by one, so it is the one who decides which
of two concurrent writes is later. A follower never applies entries in
another order, so replicas can not disagree about the order.

At the defense we show the case of two clients that write the same key at
the same time: the write that got the greater offset on the leader stays.

## Consequences

- A client does not know that its write replaced a write of another client
  (lost update).
- The offset is a valid version only with one leader and a log without gaps.
  An elected leader, or several leaders, need another version (option 3).

## Considered options

### What is the version

| Option | Pros | Cons |
|---|---|---|
| **1. Offset of the log** | • Already in the code.<br>• No clock, so no clock skew. | • Works only with one leader. |
| **2. Offset with compare-and-set**<br>The client sends the offset it has read, and the write fails if the record has a newer one. | • Detects a lost update. | • The client must keep the offset and retry. |
| **3. Timestamp or vector clock** | • Works with an elected leader or several leaders. | • Timestamps depend on the clocks of the nodes.<br>• A delete needs a tombstone, which ADR-0008 does not keep.<br>• Vector clocks leave concurrent writes for the client to merge. |
