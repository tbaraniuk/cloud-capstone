# health-endpoints Specification

## Purpose

Lets an operator or the ops agent check that a node is alive, can take
traffic, and which build it runs.

## Requirements

### Requirement: Liveness
The coordinator and every shard SHALL answer `GET /health` with status 200 and
`{"status": "ok"}` while the process runs. The answer SHALL NOT depend on other nodes or on the state of the replica.

#### Scenario: Shard that has not caught up
- **WHEN** a follower that has not caught up gets `GET /health`
- **THEN** it answers 200

### Requirement: Build version
The coordinator and every shard SHALL answer `GET /version` with status 200
and `{"version": <value of BUILD_VERSION>}`. Without `BUILD_VERSION` the value
SHALL be `unknown`.

#### Scenario: Version set
- **WHEN** a node started with `BUILD_VERSION=abc123` gets `GET /version`
- **THEN** it answers `{"version": "abc123"}`

#### Scenario: Version not set
- **WHEN** a node started without `BUILD_VERSION` gets `GET /version`
- **THEN** it answers `{"version": "unknown"}`

### Requirement: Readiness of a shard
A shard SHALL answer `GET /ready` with status 200 and `{"ready": true}` only
when it takes the traffic of its role. Otherwise it SHALL answer 503 with the
reason. A follower is not ready until it has caught up. A leader is not ready
while it catches up from its followers, or before its `/join-shard` request has
succeeded. A shard without a role is always ready.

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

### Requirement: Readiness of the coordinator
The coordinator SHALL answer `GET /ready` with status 200 and `{"ready": true}`
when at least one shard is in the ring, and with 503 and the reason otherwise.

#### Scenario: Empty ring
- **WHEN** no shard has joined and the coordinator gets `GET /ready`
- **THEN** it answers 503

#### Scenario: Shard joined
- **WHEN** one shard has joined and the coordinator gets `GET /ready`
- **THEN** it answers 200
