# read-cache Specification

## Purpose

Lets the coordinator answer repeated reads of the same key from its own memory,
so that a hot key does not cost two shard calls each time, and states how stale
such an answer may be.

## Requirements

### Requirement: Reads are answered from a cache
The coordinator SHALL answer `/read` and `/exists` from an in-memory cache
when it holds an entry for the key. On a miss it SHALL read from the shards
as before and store the answer. The answer "record not found" SHALL be stored
too. A failed read (HTTP 503) SHALL NOT be stored. One entry per table and key
SHALL serve both `/read` and `/exists`.

#### Scenario: Second read of a key
- **WHEN** a client reads a stored key twice within the TTL
- **THEN** the second call returns the same record and the coordinator sends no call to the shards for it

#### Scenario: Read, then exists
- **WHEN** a client reads a stored key and then checks the same key with `/exists` within the TTL
- **THEN** the check answers true and the coordinator sends no call to the shards for it

#### Scenario: Missing record is cached
- **WHEN** a client reads a key that is not stored twice within the TTL
- **THEN** both calls fail with HTTP 404 and only the first one calls the shards

#### Scenario: Failure is not cached
- **WHEN** a read fails with HTTP 503 because fewer than two replicas answered
- **THEN** the next read of the key calls the shards again

### Requirement: Writes drop the entry
`/create` and `/delete` SHALL drop the cache entry of their key. The entry
SHALL be dropped after the write has succeeded.

#### Scenario: Read after create
- **WHEN** a client reads a key, creates a new record under it, and reads it again
- **THEN** the second read returns the new record

#### Scenario: Read after delete
- **WHEN** a client reads a stored key, deletes it, and reads it again
- **THEN** the second read fails with HTTP 404

#### Scenario: Create after a cached "not found"
- **WHEN** a read of a missing key returned 404, and the record is then created
- **THEN** the next read returns the record

### Requirement: Entries expire
An entry SHALL NOT be used after its TTL has passed since it was stored. A
cache hit does not extend the TTL. The TTL SHALL be set by the environment
variable `CACHE_TTL_SECONDS`, with a default of 10. A TTL of 0 SHALL turn the
cache off: every read goes to the shards.

#### Scenario: Entry past its TTL
- **WHEN** a client reads a key, and reads it again after the TTL
- **THEN** the second call reads from the shards

#### Scenario: Cache off
- **WHEN** `CACHE_TTL_SECONDS` is 0 and a client reads the same key twice
- **THEN** both calls read from the shards

### Requirement: Limited staleness
A cache hit SHALL return a value that the quorum read returned or that a
write of this coordinator wrote, and that is at most one TTL old. This is an
exception to the consistency of the store; every read that does not hit the
cache keeps the guarantee of the quorum read.

#### Scenario: Write races with a read
- **WHEN** a read starts, a write of the same key finishes and drops the entry, and then the read stores its older answer
- **THEN** reads return the older value until the TTL of that entry ends, and not longer

#### Scenario: Value changed past the coordinator
- **WHEN** a record changes on the shards without a `/create` or `/delete` through this coordinator
- **THEN** a cached read may return the old value for at most one TTL

### Requirement: Limited size
The cache SHALL hold at most `CACHE_MAX_ENTRIES` entries, with a default of
10 000. When it is full and a new entry is stored, the entry that was used
least recently SHALL be dropped. A hit counts as a use.

#### Scenario: Cache full
- **WHEN** the cache holds the maximum number of entries and a read stores one more
- **THEN** the least recently used entry is dropped and the cache still holds the maximum number

#### Scenario: Hot key stays
- **WHEN** a key is read again and again while other keys fill the cache
- **THEN** the hot key stays in the cache

### Requirement: The cache is lost on restart
The cache SHALL be empty after the coordinator restarts and SHALL NOT be
saved to disk.

#### Scenario: Restart
- **WHEN** the coordinator restarts
- **THEN** the first read of every key goes to the shards
