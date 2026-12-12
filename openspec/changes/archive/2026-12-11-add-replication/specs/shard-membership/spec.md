## MODIFIED Requirements

### Requirement: Register a shard
The coordinator SHALL accept a report from the leader of a shard with the
shard name, the leader address, and the full follower list. It SHALL store
the report and answer at once, without moving rows. A report SHALL replace
the addresses of a stored name. The shard SHALL be added to the ring only by
a separate join request with the name, which migrates the rows and is
answered after the migration. The join of a name that has not reported SHALL
fail with HTTP 404.

#### Scenario: First shard joins
- **WHEN** a leader reports a shard and then joins while no shard is in the ring
- **THEN** both calls succeed and every key is owned by that shard

#### Scenario: Report without join
- **WHEN** a leader reports a shard and has not joined
- **THEN** the shard is stored and the ring is unchanged

#### Scenario: Follower list changes
- **WHEN** a leader of a registered shard reports a new follower list
- **THEN** later reads use the new list, the ring is unchanged, and no row is moved

#### Scenario: Invalid report
- **WHEN** a report has an empty shard name or an empty leader address
- **THEN** the call fails with HTTP 400 and the ring is unchanged

### Requirement: The ring survives a coordinator restart
The coordinator SHALL persist the name, the leader address, and the follower
list of every registered shard and SHALL rebuild the ring from the names at
start.

#### Scenario: Restart with running shards
- **WHEN** the coordinator is restarted while the shards keep running
- **THEN** every key has the same owner as before, and records are read without any shard registering again

### Requirement: A shard retries registration
A leader SHALL repeat its report whenever its follower list changes, and its
join request until it succeeds. Replicas SHALL accept requests while the
coordinator cannot be reached.

#### Scenario: Coordinator not ready
- **WHEN** a leader starts while the coordinator cannot be reached
- **THEN** it keeps running and the shard is registered after the coordinator becomes reachable
