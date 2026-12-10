## MODIFIED Requirements

### Requirement: Shard failure is reported
When the owner shard cannot complete a request (the leader is unreachable or
has no second replica for a write, fewer than two replicas answer a read, or the leader does not confirm a
read),
the coordinator SHALL fail the request with HTTP 503 and SHALL NOT send it to
another shard.

#### Scenario: Owner shard down
- **WHEN** a client reads a key and fewer than two replicas of the owner shard answer
- **THEN** the call fails with HTTP 503

#### Scenario: Write without a second replica
- **WHEN** a client writes while both followers of the owner shard are stopped
- **THEN** the call fails with HTTP 503
