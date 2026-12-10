## 1. Project setup

- [x] 1.1 Add `fastapi`, `uvicorn`, `httpx`, and `mmh3` (MurmurHash3) to `pyproject.toml` with `uv add`, and `pytest` as a development dependency; verify `uv sync` succeeds on Python 3.14
- [x] 1.2 Define the Pydantic request and response models of the coordinator and shard APIs; verify they import with `uv run`
- [x] 1.3 Create `src/capstone/` with `coordinator` and `shard` entry points that start a server and answer one call; verify both start with `uv run`

## 2. Ring

- [x] 2.1 Implement the immutable ring (build from shard addresses, look up owner) with Murmur3 and a fixed seed; verify unit tests for stable ownership and wrap-around
- [x] 2.2 Verify with a test that a join moves keys only to the new shard and that the share per shard is roughly even

## 3. Shard

- [x] 3.1 Implement the shard API with an in-memory dictionary (`/exists`, `/put`, `/get`, `/delete`, `/scan`); verify tests call each endpoint over HTTP
- [x] 3.2 Verify that the same key in two different tables does not collide on a shard

## 4. Table registry

- [x] 4.1 Implement `/create-table` with validation and an atomic JSON file; verify tests for duplicate names, invalid definitions, and persistence
- [x] 4.2 Verify a restart of the coordinator keeps the definitions

## 5. Record routing

- [x] 5.1 Implement key extraction from the JSON body and its errors; verify tests for missing key, non-string key, and unknown table
- [x] 5.2 Implement `/create`, `/read`, `/exists`, and `/delete` on the coordinator, forwarding to the owner shard; verify tests with two shards for every scenario in `record-routing`
- [x] 5.3 Return 503 for an empty ring and for an unreachable owner; verify with tests

## 6. Shard registration and migration

- [x] 6.1 Implement `/register-shard` (idempotent) and the shard's own call on start; verify a shard that starts registers itself
- [x] 6.2 Persist the shard addresses with an atomic write and rebuild the ring at start; verify a test that restarts the coordinator and reads existing records with no new registration
- [x] 6.3 Implement the rebalance under the lock (copy, save the address, delete); verify a test that writes rows to one shard, registers a second, and finds every row on its owner with none lost or duplicated
- [x] 6.4 Implement the cleanup step before the copy, skipped for an empty ring; verify a test that a stale copy does not bring back a deleted record or overwrite a newer one
- [x] 6.5 Verify requests during a migration wait, and a migration that fails before the address is saved returns an error, keeps the old ring, and succeeds on a rerun

## 7. End to end

- [x] 7.1 Add a README section on how to start the coordinator and two shards locally and how to call them with `curl`; verify by following it from a clean checkout
