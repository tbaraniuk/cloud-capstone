## MODIFIED Requirements

### Requirement: Readiness of a shard
A shard SHALL answer `GET /ready` with status 200 and `{"ready": true}` only
when it takes the traffic of its role. Otherwise it SHALL answer 503 with the
reason. A follower is not ready until it has caught up. A leader is not ready
while it catches up from its followers, or before its join has finished (the
status of the coordinator is `done`). A shard without a role is always ready.

#### Scenario: Follower catching up
- **WHEN** a follower that started with an empty disk has not caught up and gets `GET /ready`
- **THEN** it answers 503

#### Scenario: Follower caught up
- **WHEN** a follower has caught up and gets `GET /ready`
- **THEN** it answers 200

#### Scenario: Leader not joined
- **WHEN** a leader that has a coordinator but has not joined the ring gets `GET /ready`
- **THEN** it answers 503, and after the join it answers 200

#### Scenario: Leader catching up
- **WHEN** a leader with an empty disk waits for its followers and gets `GET /ready`
- **THEN** it answers 503
