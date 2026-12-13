## RENAMED Requirements

- FROM: `### Requirement: A shard retries registration`
- TO: `### Requirement: A shard retries until it has joined`

## MODIFIED Requirements

### Requirement: Register a shard
The coordinator SHALL accept a report from a shard with its name, the address
of its leader, and the addresses of its followers. A reported shard SHALL NOT
be in the ring and SHALL NOT receive records until it has joined.

#### Scenario: First shard registers
- **WHEN** a shard registers (reports) while no shard has joined
- **THEN** the call succeeds and the shard is stored, but the ring is empty

#### Scenario: Registering the same shard again
- **WHEN** a shard that has joined registers again
- **THEN** the call succeeds, the new addresses are stored, the shard stays in the ring, and no row is moved

#### Scenario: Invalid address
- **WHEN** a shard registers with an empty name or an empty leader address
- **THEN** the call fails with HTTP 400 and nothing is stored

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
- **WHEN** a new shard joins a ring of N shards
- **THEN** only keys that now hash to the new shard change owner, and no key moves between two old shards

### Requirement: The ring survives a coordinator restart
The coordinator SHALL persist every reported shard and whether it has joined,
and SHALL rebuild the ring from the shards that have joined at start. A join
that was running at the restart is lost, and its status SHALL be `idle`.

#### Scenario: Restart with running shards
- **WHEN** the coordinator is restarted while the shards keep running
- **THEN** every key has the same owner as before, and records are read without any shard reporting again

#### Scenario: Restart during a join
- **WHEN** the coordinator is restarted while a join runs
- **THEN** the ring is the one before the join, and the status of the shard is `idle`

### Requirement: No shard available
The coordinator SHALL fail any record request with HTTP 503 while no shard
has joined.

#### Scenario: Empty ring
- **WHEN** a client creates a record before any shard has joined
- **THEN** the call fails with HTTP 503

### Requirement: A shard retries until it has joined
A shard SHALL accept requests before it has joined. It SHALL report to the
coordinator and ask to join until the status of its join is `done`. While the
status is `running` it SHALL ask for the status. After `failed`, or `idle`, it
SHALL ask to join again after a pause.

#### Scenario: Coordinator not ready
- **WHEN** a shard starts while the coordinator cannot be reached
- **THEN** the shard keeps running and joins after the coordinator becomes reachable

#### Scenario: Join fails
- **WHEN** the status of the join becomes `failed`
- **THEN** the shard logs the reason and asks to join again

## REMOVED Requirements

### Requirement: Rows move to the new owner on registration
**Reason**: Registration only stores the report. The rows move when the shard
joins, in a background task, and while they move reads continue and writes wait.
**Migration**: See the requirements "Join of a shard" and "Leave of a shard".

## ADDED Requirements

### Requirement: Join of a shard
The coordinator SHALL start the move of the rows to a reported shard on
`POST /join-shard` and SHALL answer at once with the state of the join. The
state, from `GET /join-status/{name}`, SHALL be `idle` (no join has run or its
task was lost), `running`, `done` (the shard is in the ring and the old copies
are deleted), or `failed` with the reason. A second `POST /join-shard` while a
join runs SHALL NOT start another one. A shard that has not reported SHALL get
HTTP 404 from both. No row SHALL be lost. Each row SHALL be on exactly one
shard after the state is `done`.

#### Scenario: Join with existing data
- **WHEN** a second shard joins while the first holds rows
- **THEN** after the state is `done`, each row is stored on exactly the shard its key hashes to, and a read of any existing record still returns it

#### Scenario: Reads continue and writes wait
- **WHEN** a record is read and another is written while the rows move
- **THEN** the read is answered from the old ring, and the write is answered after the ring has changed

#### Scenario: Second request while a join runs
- **WHEN** `POST /join-shard` is sent for a shard whose join runs
- **THEN** the answer is `running` and no second move starts

#### Scenario: Join fails before the ring changes
- **WHEN** a shard cannot be reached during the move
- **THEN** the state is `failed` with the reason, the ring is unchanged, writes resume, a read of any existing record still returns it, and a new `POST /join-shard` completes the join

#### Scenario: Stale copies are not brought back
- **WHEN** a shard holds a copy of a record it does not own, the record is then deleted or replaced, and another shard joins
- **THEN** the stale copy is removed, and the record stays deleted or keeps its newer value

#### Scenario: Unknown shard
- **WHEN** `POST /join-shard` or `GET /join-status/{name}` names a shard that has not reported
- **THEN** the call fails with HTTP 404

### Requirement: Leave of a shard
The coordinator SHALL move the rows of a shard to the owners in the ring
without it on `POST /leave-shard`, take the shard out of the ring, and answer
after that. Reads SHALL continue and writes SHALL wait while the rows move. The
last shard in the ring SHALL NOT leave.

#### Scenario: Leave with existing data
- **WHEN** a shard leaves a ring of two shards
- **THEN** after the call returns, every row is readable from the remaining shard

#### Scenario: Last shard
- **WHEN** the only shard in the ring asks to leave
- **THEN** the call fails with HTTP 409 and the ring is unchanged

#### Scenario: Unknown shard
- **WHEN** a shard that has not reported asks to leave
- **THEN** the call fails with HTTP 404

#### Scenario: Move fails
- **WHEN** a shard cannot be reached during the move
- **THEN** the call fails with HTTP 503, the ring is unchanged, and writes resume
