# shard-membership Specification

## Purpose
Defines how shards announce themselves to the coordinator, how the
coordinator decides which shard owns a key with a consistent hash ring
(ADR-0004), and how existing rows are moved when the set of shards
changes.

## Requirements

### Requirement: Register a shard
The coordinator SHALL accept a registration call from a shard with the
shard's network address. After registration the shard SHALL be a member of
the ring and SHALL receive records that hash to it.

#### Scenario: First shard registers
- **WHEN** a shard registers while no shard is registered
- **THEN** the call succeeds and every key is owned by that shard

#### Scenario: Registering the same shard again
- **WHEN** a shard registers with an address that is already registered
- **THEN** the call succeeds, the ring is unchanged, and no row is moved

#### Scenario: Invalid address
- **WHEN** a shard registers with an empty address
- **THEN** the call fails with HTTP 400 and the ring is unchanged

### Requirement: Key ownership by consistent hashing
The coordinator SHALL choose the owner of a key by hashing the table name
together with the partition key value and taking the first virtual node
clockwise on the ring. The same table and partition key SHALL always map
to the same shard while the set of shards does not change. A hash SHALL
NOT depend on the sort key, so all records of one partition key are on
one shard.

#### Scenario: Stable ownership
- **WHEN** the same table name and partition key value are routed twice with no shard change in between
- **THEN** both are routed to the same shard

#### Scenario: Same partition key, different sort keys
- **WHEN** two records of one table have the same partition key and different sort keys
- **THEN** both are owned by the same shard

#### Scenario: Minimal movement when a shard joins
- **WHEN** a new shard registers in a ring of N shards
- **THEN** only keys that now hash to the new shard change owner, and no key moves between two old shards

### Requirement: Rows move to the new owner on registration
When a registration changes the ring, the coordinator SHALL move every row
that is not on the shard that now owns its key to that shard, before the
registration call returns. No row SHALL be lost. After a successful
registration each row SHALL be on exactly one shard. A failed registration
MAY leave extra copies on shards that do not own them; they SHALL NOT be
moved to the owner.

#### Scenario: Join with existing data
- **WHEN** a second shard registers while the first holds rows
- **THEN** after the call returns, each row is stored on exactly the shard its key hashes to, and a read of any existing record still returns it

#### Scenario: Requests during migration
- **WHEN** a client sends a record request while a migration is running
- **THEN** the request is answered only after the migration ends, and the answer reflects the rows in their final places

#### Scenario: Migration fails
- **WHEN** a shard cannot be reached during migration
- **THEN** the registration call fails and the coordinator reports the error

#### Scenario: Migration fails before the ring changes
- **WHEN** a migration fails before the new shard is added to the ring
- **THEN** the ring is unchanged, a read of any existing record still returns it, and registering the shard again completes the migration

#### Scenario: Stale copies are not brought back
- **WHEN** a shard holds a copy of a record it does not own, the record is then deleted or replaced, and another shard registers
- **THEN** the stale copy is removed, and the record stays deleted or keeps its newer value

### Requirement: The ring survives a coordinator restart
The coordinator SHALL persist the address of every registered shard and
SHALL rebuild the ring from these addresses at start.

#### Scenario: Restart with running shards
- **WHEN** the coordinator is restarted while the shards keep running
- **THEN** every key has the same owner as before, and records are read without any shard registering again

### Requirement: No shard available
The coordinator SHALL fail any record request with HTTP 503 while no
shard is registered.

#### Scenario: Empty ring
- **WHEN** a client creates a record before any shard has registered
- **THEN** the call fails with HTTP 503

### Requirement: A shard retries registration
A shard SHALL accept requests before it registers, and SHALL repeat the
registration until it succeeds.

#### Scenario: Coordinator not ready
- **WHEN** a shard starts while the coordinator cannot be reached
- **THEN** the shard keeps running and is registered after the coordinator becomes reachable
