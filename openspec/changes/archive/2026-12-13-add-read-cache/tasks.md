## 1. Cache

- [x] 1.1 Add a cache class (OrderedDict, TTL, LRU, `get`, `put`, `drop`) in its own module; verify unit tests cover a hit, an expired entry, eviction of the least recently used entry, that a hit protects a key from eviction, and TTL 0 storing nothing

## 2. Coordinator

- [x] 2.1 Read `CACHE_TTL_SECONDS` and `CACHE_MAX_ENTRIES` at start-up, and answer `/read` and `/exists` from the cache with one entry per key (a 404 included, a 503 not stored); verify with tests that a second read, and an `/exists` after a read, call no shard
- [x] 2.2 Drop the entry in `/create` and `/delete` after the leader answered; verify with tests for read-after-create, read-after-delete, and create after a cached "not found"
- [x] 2.3 Write `CacheHits` and `CacheMisses` (none when the cache is off); verify with tests on the EMF lines of a hit, a miss, and TTL 0

## 3. Docs

- [x] 3.1 Update `adrs/0017-read-cache.md` to say that `/read` and `/exists` share one entry per key, and that `/exists` on a miss reads `/get`; verify the text matches design.md
