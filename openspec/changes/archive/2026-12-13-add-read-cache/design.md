## Context

See proposal.md - Why. [ADR-0017](../../../adrs/0017-read-cache.md) fixes
where the cache lives (the coordinator process), what is cached, how entries
end, and the size limit. A read goes through `read_owner` (quorum read,
[ADR-0008](../../../adrs/0008-replica-synchronisation.md)); writes go through
`call_leader`.

## Goals / Non-Goals

**Goals:** fewer shard calls and less coordinator CPU for hot keys, with a
known upper limit of staleness.

**Non-Goals:** several coordinators (the cache is per process and correct only
with one), a cache in the shards or in Redis.

## Decisions

- **Own cache class, not a library.** An `OrderedDict` maps the key to the
  answer and the time it was stored. A hit calls `move_to_end` (LRU); a store
  into a full cache calls `popitem(last=False)`. A library such as
  `cachetools` would add a dependency for about 25 lines.
- **One entry per `(table, partition key, sort key)`, holding the answer of the
  shard `/get`** (the record or `None`). `/exists` is `record is not None`.
  The ADR says `/read` and `/exists` have separate answers; one entry is used
  instead, so that a key takes one of the 10 000 places and one drop on write is
  enough. Cost: a miss of `/exists` calls `/get` on the shards, which sends
  the whole record instead of a flag. ADR-0017 is updated to say this.
- **The cache is checked in the handlers, before the lock.** A hit does not
  take `lock.shared()` and does not call `read_owner`. This is also why a hit
  does no read repair.
- **Single asyncio thread, no lock.** The cache has no `await` between its
  check and its change, so no extra lock is needed.
- **Drop after the write succeeds.** `/create` and `/delete` drop the entry
  after the leader answered. Dropping before would let a concurrent read store
  the old value again while the write is still running. The remaining race
  (ADR-0017, Consequences) is bounded by the TTL.
- **Failures are not stored.** Only a successful quorum read, including
  "not found", creates an entry.
- **Configuration.** `CACHE_TTL_SECONDS` (default 10) and `CACHE_MAX_ENTRIES`
  (default 10 000) are read at start-up. TTL 0 turns the cache off, so
  Workload B can compare runs with and without it. The values are a start
  (ADR-0017); Workload B shows whether they change.
- **Metrics.** `CacheHits` and `CacheMisses` use `metrics.emit` with
  `METRIC_DIMENSIONS`, like `ReadRepairs`.

## Risks / Trade-offs

- [A hit may return an old value for up to the TTL] → short TTL; the guarantee
  holds for every read past the cache; written in ADR-0017.
- [The cache is correct only with one coordinator] → ADR-0014 adds shards, not
  coordinators. If a second coordinator is added, the cache must be revisited.
- [A burst of reads of unique missing keys fills the cache with "not found"] →
  the size limit and LRU keep the memory bounded; hot keys are not pushed out
  while they are read.
- [Time source] → `time.monotonic()`, so a clock change does not extend or cut
  a TTL.
