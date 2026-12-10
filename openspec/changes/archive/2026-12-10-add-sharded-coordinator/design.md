## Context

ADR-0004 (hash ring with virtual nodes, Murmur3-32), ADR-0005 (HTTP API
with JSON, one POST per operation), and ADR-0006 (partition key plus sort key, no suffix)
are fixed. The repo has only IaC and docs. The Python version is 3.14 and
the environment is managed with `uv`. All data is small and kept in memory.

Three processes take part: a client, one coordinator, and one or more
shards. The coordinator holds no records. It holds table definitions,
shard addresses, and the ring.

## Goals / Non-Goals

**Goals:**
- A coordinator and shards that run locally and satisfy the three specs.
- Code the author can explain without notes at the defense: small modules,
  no framework beyond the HTTP library.

**Non-Goals:**
- Shard removal, failure detection, replication (M3), and scaling the
  coordinator itself.
- Rebalancing without blocking requests.
- Authentication between components.

## Decisions

### One package, two entry points

One `uv` project, `src/capstone/`, with `coordinator` and `shard` run as
separate processes.

The structure is flat, with no subpackages: `ring.py`, `coordinator.py`,
and `shard.py` in `src/capstone/`.

*Alternative:* two projects. Rejected: both processes use the shard API,
so it would need a third package.

### Communication

```mermaid
flowchart LR
    C[Client] -->|table and record requests| K[Coordinator]
    K -->|put, get, exists, delete, scan| S[Shards]
    S -->|register-shard| K
```

Table definition and record requests:

```mermaid
sequenceDiagram
    participant C as Client
    participant K as Coordinator
    participant S as Owner shard

    C->>K: POST /create-table {name, partition_key, sort_key?}
    Note over K: write the table definitions file
    K-->>C: {}

    C->>K: POST /create {table, record}
    Note over K: shared lock, take the key attributes,<br/>hash table + partition key, find the owner
    K->>S: POST /put {table, partition_key, sort_key, record}
    S-->>K: {}
    K-->>C: {}
```

`/read`, `/exists`, and `/delete` follow the same path as `/create`:

| Client to coordinator | Coordinator to shard |
|-----------------------|----------------------|
| `/read`               | `/get`               |
| `/exists`             | `/exists`            |
| `/delete`             | `/delete`            |

Shard registration and migration:

```mermaid
sequenceDiagram
    participant N as New shard
    participant K as Coordinator
    participant O as Old shards

    N->>K: POST /register-shard {address}
    Note over K: exclusive lock, record requests wait

    Note over K,O: step 0, clean up (skipped if the old ring is empty)
    K->>O: POST /scan
    O-->>K: rows (NDJSON)
    K->>N: POST /scan
    N-->>K: rows (NDJSON)
    K->>O: POST /delete (rows not owned under the old ring)
    K->>N: POST /delete (rows not owned under the old ring)

    Note over K,O: step 1, copy
    K->>O: POST /scan
    O-->>K: rows (NDJSON)
    K->>N: POST /put (rows the new shard owns)

    Note over K: step 2, save the address, replace the ring

    Note over K,O: step 3, delete the moved rows
    K->>O: POST /delete

    Note over K: release the lock
    K-->>N: {}
```

### HTTP API

Every operation is a `POST` with a JSON body.

Coordinator:

| Path              | Request body                              | Response     |
|-------------------|-------------------------------------------|--------------|
| `/create-table`   | `{"name", "partition_key", "sort_key"?}`  | `{}`         |
| `/create`         | `{"table", "record"}`                     | `{}`         |
| `/read`           | `{"table", "key"}`                        | `{"record"}` |
| `/exists`         | `{"table", "key"}`                        | `{"exists"}` |
| `/delete`         | `{"table", "key"}`                        | `{}`         |
| `/register-shard` | `{"address"}`                             | `{}`         |

`/register-shard` is called by shards, not by clients. Nothing restricts
who can call it.

Shard, for the coordinator only:

| Path      | Request body                                       | Response     |
|-----------|----------------------------------------------------|--------------|
| `/put`    | `{"table", "partition_key", "sort_key", "record"}` | `{}`         |
| `/get`    | `{"table", "partition_key", "sort_key"}`           | `{"record"}` |
| `/exists` | `{"table", "partition_key", "sort_key"}`           | `{"exists"}` |
| `/delete` | `{"table", "partition_key", "sort_key"}`           | `{}`         |
| `/scan`   | `{}`                                               | NDJSON       |

`/scan` streams all rows as NDJSON (Newline Delimited JSON), one row per
line. It is used by migration.

An error response is `{"detail": "..."}` with status 400, 404, 409, or
503. FastAPI answers an invalid body with 422 by default; this is
overridden to 400.

A record is a JSON object. The coordinator reads the key attributes from it
and forwards the whole record to the shard. The shard does not know table
definitions: it receives the table name, the partition key, the sort key
(empty if none), and the record.

*Alternative:* the shard exposes the same API as the coordinator.
Rejected: the shard would have to parse records and know tables, and the
coordinator is the only place that should.

### Async server

The coordinator and the shards are async FastAPI applications served by
Uvicorn. The coordinator calls the shards with the async client of
`httpx`.

### Ring: sorted list and binary search

The ring is immutable: it is built from a list of shard addresses, and a
change of the shards builds a new ring. Migration uses the old and the new
ring at the same time.

The ring is a sorted list of `(hash, shard address)` points. Each shard
adds `K` points, hashed from `address#i`. A lookup uses binary search for
the first point at or after the key hash, wrapping to the first point.
The key hash input is `table + separator + partition key`. The hash is
`mmh3.hash` with `signed=False`, so the result is in `0`–`2^32-1`.

*Alternative:* a tree or a library. Rejected: with few shards a sorted
list is enough and easy to explain. Building the ring on a shard join costs
`O(shards × K log)`.

### Shard registration: addresses from environment variables

On start a shard calls `/register-shard` with one parameter, its own network
address. It takes this address and the coordinator address from
environment variables. Its own address is the one the coordinator can
reach, which may differ from the one the shard listens on.

### Shard addresses: persisted, the ring is rebuilt

The coordinator writes the shard addresses to a JSON file, with the same
atomic write as the table definitions. At start it reads them and computes
the ring again. The points depend only on the addresses, `K`, and the
hash seed, so the ring is the same as before the restart.

*Alternative:* persist the ring points. Rejected: they are derived from
the addresses.

### Migration: full rebalance under a lock

`/register-shard` takes an exclusive lock and does these steps:

0. Clean up: call `/scan` on every shard, including the new one, and delete
   the rows that the shard does not own under the old ring. Skipped when
   the old ring is empty.
1. Copy to the new shard every row that it owns under the new ring.
2. Save the new address to the file and replace the ring with the new one.
3. Delete the copied rows from the old shards.

The lock is released and the call returns. Record requests take the shared
side of the same lock, so they wait during migration.

A failure before step 2 leaves the old ring, and all rows are still on
their old owners. A failure in step 3 leaves extra copies on shards that
do not own them.

Step 0 removes such copies, and the partial copies of a failed attempt.
Without it, a later migration could move a stale copy to the owner and
bring back a deleted record or overwrite a newer one.

*Alternatives:* compute the moved ranges from the ring and ask only the
affected shards for them (faster, more code); online migration with dual
reads (no downtime, much more code). Both rejected for M2.

### Table definitions: a JSON file, atomic write

The registry is a map held in memory and written to one JSON file on each
`/create-table`. The write goes to a temporary file in the same directory,
then a rename, so a crash cannot leave a half-written file. The path is
set by an environment variable. The file is read at start.

*Alternative:* SQLite. Rejected: one small map does not need it.

### Shard storage: a dictionary

A shard holds a dictionary keyed by `(table, partition key, sort key)`
with the record as value, in memory. Nothing is persisted: a restarted
shard is empty. Durability is M3.

### Key attributes are strings

JSON has one number type, so `42` and `42.0` are the same number but would
give different text to hash. Allowing only string key attributes removes
this ambiguity.

## Risks / Trade-offs

- [The lock stops all traffic during a shard join] → Acceptable for small
  data. Noted at the defense as the first thing to improve.
- [The coordinator is a single point of failure] → After a restart it
  rebuilds the ring from the saved addresses. Scaling the coordinator is
  question 7 of M2 and is answered in the ADR, not implemented here.
- [A shard that dies is still in the ring] → Requests to its keys fail with
  503. Removal is out of scope.
- [The migration reads every row through the coordinator] → Cost grows with
  data size. Fine for the benchmark sizes planned for M2.
