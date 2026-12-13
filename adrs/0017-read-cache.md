# ADR-0017: Read cache in the coordinator

- **Milestone:** ADV-2 — Adding a caching layer for quick responses

## Glossary

- **Cache-aside:** the coordinator reads the cache first. On a miss it reads
  from the shards and puts the answer into the cache.
- **TTL (time to live):** how long an entry stays in the cache before it is
  dropped.
- **Quorum read:** a read from 2 of 3 replicas (R = 2),
  see [ADR-0008](0008-replica-synchronisation.md).

## Context

A read costs the coordinator two calls to the shards, a comparison of the
answers, and a lock. In the Fargate benchmark the coordinator was at 100% CPU
and each shard at 4–7% ([Benchmark](../docs/Benchmark.md)). The workload is
zipfian, so a few keys get most of the reads.

## Decision

- **Where:** a cache in the memory of the coordinator process.
- **What:** the answer of the shards for a key, cache-aside. `/read` and
  `/exists` share one entry per key, so a miss of `/exists` reads the whole
  record from the shards. The answer "record not found" (404) is cached too.
- **Invalidation:** `/create` and `/delete` drop the entry of their key.
- **TTL:** 10 seconds, as a start. Workload B with several TTL values will
  show if it must change.
- **Size:** at most 10 000 entries, as a start. When the cache is full, the
  entry that was used longest ago is dropped (LRU, least recently used).
  10 000 is the number of records in the benchmark, so all of them fit.

### Why the TTL is short

The store is CP (consistent, partition tolerant): a read without the cache
returns what two replicas confirmed. A cache hit skips the quorum read, so it
can return an older value. This is a deliberate exception, and the TTL is the
upper limit of how old that value can be. A short TTL keeps the exception
narrow. The guarantee of the store holds for every read that goes past the
cache.

## Consequences

- A hit does no quorum read and no read repair.
- The invalidation does not close one race: a read starts, a write finishes
  and drops the entry, then the read puts the old value into the cache. The
  entry stays old until its TTL ends, at most 10 seconds.
- A cached "not found" saves the shard calls for a key that does not exist.
  If a record is created after that, `/create` drops the entry. The same
  race as above can leave "not found" for up to 10 seconds.
- The cache is lost when the coordinator restarts. Reads are slower until it
  fills again.
- The cache lives in the memory of the coordinator task (1 GiB).
- Nothing is added to the monthly cost and no new component can fail.
- The cache is per process. It stays correct only while there is one
  coordinator. With two coordinators, a write through one would not drop the
  entry in the other, and only the TTL would limit the age of the value.

## Considered options

### Where the cache lives

1. **In the coordinator process.** Chosen. A hit costs no network call and
   removes both shard calls. There is one coordinator
   ([ADR-0014](0014-autoscaling-mechanism.md) adds shards, not coordinators),
   so there is one cache.
2. **Redis (ElastiCache).** A hit costs one network call, about 0.3–1 ms. A
   miss costs this call on top of the current read. It is a separate node,
   paid for every hour, and a new thing that can fail. It would be shared by
   several coordinators, but there is only one.
3. **In the memory of each shard.** It does not remove the quorum read, which
   is the expensive part, because the coordinator still calls two replicas.

### What happens when the cache is full

The TTL alone does not limit the size: an entry that nobody reads again stays
in memory, and a flood of requests for keys that do not exist (the cache
holds "not found" too) adds one entry per key.

1. **LRU.** Chosen. With zipfian reads the hot keys are used all the time, so
   they stay. Rarely used keys leave first.
2. **FIFO (drop the oldest insert).** A hot key that was inserted long ago is
   dropped although it is read every second.
3. **TTL and a background sweep only.** A burst of unique keys fills the
   memory before the next sweep.
4. **Random drop.** It can drop a hot key.
5. **LFU (least frequently used).** With a TTL of 10 seconds the counter of
   uses covers a very short time, so it says little. It needs more
   bookkeeping than LRU.

### How entries are invalidated

1. **TTL only.** A client may not see its own write for up to the TTL.
2. **Drop on write only.** If the drop is lost or the race above happens, the
   old value stays with no limit.
3. **Drop on write and TTL.** Chosen. The TTL limits the age of the value in
   the cases the drop does not cover.
