## ADDED Requirements

### Requirement: Cache hits and misses
When the cache is on, the coordinator SHALL write `CacheHits` (1, `Count`) for
a `/read` or `/exists` call answered from the cache, and `CacheMisses` (1,
`Count`) for one that went to the shards, with the dimensions `role` and
`shard`. When the cache is off, it SHALL write neither.

#### Scenario: Hit
- **WHEN** the coordinator answers a read from the cache
- **THEN** it writes `CacheHits` 1

#### Scenario: Miss
- **WHEN** the coordinator reads from the shards because the cache has no entry
- **THEN** it writes `CacheMisses` 1

#### Scenario: Cache off
- **WHEN** `CACHE_TTL_SECONDS` is 0 and a client reads a key
- **THEN** no cache metric is written
