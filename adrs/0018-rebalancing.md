# ADR-0018: Rebalancing algorithm

- **Milestone:** M5 — Preparing for production

## Glossary

- **Rebalancing:** moving keys between shards after the set of shards in the
  ring changed, so every key is on the shard that owns it.
- **Join:** a new shard enters the ring ([ADR-0004](0004-consistent-hashing.md)).
- **Leave:** a shard is taken out of the ring before it stops.
- **Write gate:** a switch in the coordinator. While it is closed, write
  requests wait. Reads are not affected.

## Context

When a shard joins or leaves, some keys get a new owner, and their rows must
move. The ring ([ADR-0004](0004-consistent-hashing.md)) says which keys move.
This ADR decides how they move: what is blocked meanwhile, who runs the move,
and what happens when it fails.

## Decision

- **What moves:** only the rows whose owner differs between the old and the
  new ring. The coordinator finds them by scanning every row of every shard
  and asking the new ring for its owner.
- **Join, in order:**
  1. Close the write gate and wait for the writes in flight.
  2. Delete leftovers of earlier failed moves on the new shard.
  3. Read each old shard once: delete its leftovers, and copy the rows that
     the new ring gives to the new shard.
  4. Switch the ring under an exclusive lock: disk first, then memory.
  5. Open the write gate.
  6. Delete the old copies.
- **Leave, in order:** the same, but the rows go from the leaving shard to the
  other shards, and there is no step 6: the shard stops, and the next join
  deletes the leftovers.
- **Blocking:** writes wait, reads continue from the old ring. The new shard is
  not in the ring, so no read reaches it, and the old shards keep all their rows
  until the switch.
- **Join is a background task.** `/join-shard` answers "accepted" at once, and
  the coordinator moves the rows in a task. A new endpoint returns the state of
  the move: running, done, or failed with the reason. A second
  `/join-shard` while a move runs does not start another one.
- **Leave is a request.** `/leave-shard` answers after the move. The executor
  must wait for it, because the services of the shard stop right after.
- **Failure:** the ring changes only at step 4, so a failed move leaves the old
  ring in force. The state becomes "failed", and the shard calls
  `/join-shard` again. Leftovers are deleted at steps 2 and 3 of the next join.

Writes wait for the whole scan and copy. The wait grows with the amount of data
in all shards, not only with the moved part. We accept this limit. There is no
action that evens out the shards without a change of the shard set: the ring
depends only on the shard names.

## Considered options

### How the moved rows are found

1. **Full scan of all shards (chosen).** Every row is read and checked against
   the new ring. The time of the move, and so the write pause, grows with all
   the data, though only about 1/(N+1) of it moves. It needs nothing from the
   shard besides the scan it already has.
2. **Scan only the arcs of the ring taken by the new virtual nodes.** Only the
   moved rows are read. The shard must be able to return its rows by a range of
   hash values, so it needs an index of rows by hash.

### Order of the steps

1. **Copy, switch, delete (chosen).** A crash before the switch leaves extra
   rows on the new shard, and a crash after it leaves old copies. Both are
   never read, because the ring does not point to them, and the next join
   deletes them. Data is never lost.
2. **Switch first, and read from the old shard when the new one has no row.**
   No copy is needed before the switch, but every read in the meantime may
   check two shards. A write to a row that is not copied yet can be overwritten
   by the copy of the older value.

### What is blocked while the rows move (join)

1. **Everything.** Reads and writes both wait. The rule is the simplest, but
   the system is down for the whole move.
2. **Only writes (chosen).** A row cannot change while it is copied, so no
   copy is stale. Reads are served by the old shards.
3. **Two phases: copy without blocking, then a short lock for the changes.**
   The pause is the shortest, but the coordinator must track every row written
   during the copy, and a missed row is lost at the switch.

### Who runs the join

1. **The request of the shard stays open until the move ends.** If the
   coordinator crashes, the connection breaks, and the shard repeats the
   request. No state is kept, but the coordinator cannot show that a move is
   running.
2. **A background task with a status endpoint (chosen).** The move is visible
   and a failure has a reason. The cost is a state in the coordinator, and a
   crash of the coordinator kills the task, so the shard must ask again.

### Who repeats a failed join

1. **The shard (chosen).** It sees "failed" in the status and calls
   `/join-shard` again after a pause. The coordinator keeps no retry policy.
   Every attempt closes the write gate again.
2. **The coordinator.** It makes several attempts before it sets "failed". The
   shard only waits, but the coordinator must own the number of attempts.
