## Why

In the Fargate benchmark the coordinator was at 100% CPU and each shard at
4–7%. A read costs the coordinator two shard calls, a comparison, and a lock,
and the workload is zipfian, so a few keys get most of the reads.
[ADR-0017](../../../adrs/0017-read-cache.md) puts a read cache in the
coordinator process (milestone ADV-2).

## What Changes

- The coordinator keeps one cache entry per key: the answer of the owner
  shard (the record, or "not found"). `/read` and `/exists` are both answered
  from it, cache-aside.
- `/create` and `/delete` drop the entry of their key. An entry also ends
  after a TTL (time to live). The cache holds at most a fixed number of
  entries and drops the least recently used one when full.
- TTL and size come from the environment (defaults 10 seconds and 10 000).
  A TTL of 0 turns the cache off, so Workload B can run with and without it.
- The coordinator writes the metrics `CacheHits` and `CacheMisses`.
- **A cache hit can return a value older than the quorum read would.** This
  is a deliberate exception to the consistency of the store; the TTL is the
  upper limit of the age.

Out of scope: a cache shared by several coordinators (Redis), caching in the
shards, a dashboard widget for the hit rate, the Workload B measurements.

## Capabilities

### New Capabilities

- `read-cache`: what is cached, when an entry ends, how stale a hit may be,
  and the limit of the cache size.

### Modified Capabilities

- `metrics`: adds the metrics `CacheHits` and `CacheMisses`.

## Impact

- Code: `src/capstone/coordinator.py` (`/read`, `/exists`, `/create`,
  `/delete`) and a small cache class.
- Infrastructure: none. The cache lives in the memory of the coordinator task
  (1 GiB); no new component and no change to the monthly cost.
- Docs: `adrs/0017-read-cache.md` says that `/read` and `/exists` have
  separate answers; this change keeps one entry per key (see design.md), so the
  ADR text is updated.
