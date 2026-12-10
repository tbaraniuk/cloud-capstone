## Why

M2 asks for a coordinator that spreads table records over several shards
with consistent hashing. ADR-0004, ADR-0005, and ADR-0006 fix the ring,
the API protocol, and the key model, but no code exists yet. This change
builds the first working version of the coordinator and the shards.

## What Changes

- Add a Python project managed with `uv`: two processes, a coordinator and
  a shard, with an HTTP API with JSON (FastAPI).
- The coordinator keeps table definitions (several named tables, with a
  partition key attribute and an optional sort key attribute) and persists
  them to a file.
- A client sends a record as a JSON object. The coordinator takes the
  key attributes out of it, hashes `table + partition key`, and forwards
  `Exists`, `Create`, `Read`, and `Delete` to the shard that owns the hash.
- Shards register themselves in the coordinator with a registration
  endpoint. The coordinator keeps a hash ring with virtual nodes
  (Murmur3, ADR-0004). It persists the shard addresses to a file and
  rebuilds the ring from them after a restart.
- When a shard registers while data exists, the coordinator migrates the
  rows that now belong to the new shard.
- Shards keep rows in memory. Durability is M3.

Out of scope: IaC for the application, CI/CD, and the YCSB benchmark (M2
tasks 5–7), shard removal and failure handling, sort-key range queries,
and hot-key suffixes (ADR-0006).

## Capabilities

### New Capabilities

- `table-registry`: registering a table definition and persisting it on
  the coordinator.
- `shard-membership`: the shard registration endpoint, the hash ring and
  its persistence, and migration of rows when a shard joins.
- `record-routing`: `Exists`, `Create`, `Read`, and `Delete` for a record,
  routed to the owning shard.

### Modified Capabilities

None.

## Impact

- New code: `src/capstone/` and tests.
- `pyproject.toml`: runtime dependencies (`fastapi`, `uvicorn`, `httpx`,
  a Murmur3 package) and `pytest` for development.
  `requires-python` is `>=3.14` today, so every dependency must support it.
- No cloud resources are created or changed.
