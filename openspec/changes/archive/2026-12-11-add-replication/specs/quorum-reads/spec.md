## Purpose

Defines how the coordinator reads a record from the replicas of a shard, so
that reads are spread over all replicas and see every confirmed write.

## ADDED Requirements

### Requirement: Read two of three replicas
For a read or an exists request the coordinator SHALL ask two replicas of the
owner shard. Each answers with the record or "not found" and its last applied
offset. If both answers have the same record, the coordinator SHALL return it.
Otherwise it SHALL ask the leader to wait until the greater offset is on two
replicas, and then return the record with the greater offset. If the leader
does not confirm before a timeout, the read SHALL fail with HTTP 503.

#### Scenario: One replica is behind a delete
- **WHEN** one asked replica has applied a delete and the other has not
- **THEN** the answer is "not found"

#### Scenario: Read after a confirmed write
- **WHEN** a write is confirmed and the coordinator then asks any two replicas
- **THEN** the answer contains that write or a later one

#### Scenario: Different records
- **WHEN** the two asked replicas answer different records
- **THEN** the coordinator answers only after the leader confirms that the greater offset is on two replicas

#### Scenario: No older record after a newer one
- **WHEN** a read returns a record
- **THEN** no later read returns an older record of that key

#### Scenario: Leader down
- **WHEN** the leader is stopped and both followers answer the same record
- **THEN** the read succeeds

#### Scenario: Leader down and different records
- **WHEN** the leader is stopped and the two followers answer different records
- **THEN** the read fails with HTTP 503

### Requirement: Only caught-up followers serve reads
The coordinator SHALL read only from the leader and from the followers in the
list the leader reported. The leader SHALL add a new follower to that list
only after it has caught up.

#### Scenario: New follower is catching up
- **WHEN** a follower sends its first request and has not received all entries yet
- **THEN** the coordinator does not read from it

### Requirement: Reads are balanced
The coordinator SHALL spread reads so that all three replicas of a healthy
shard serve about the same number of them.

#### Scenario: Many reads
- **WHEN** many records of one shard are read and all replicas are up
- **THEN** each replica serves about two thirds of the reads

### Requirement: One follower down
A read SHALL succeed while the leader and one listed follower of the shard
answer.

#### Scenario: One follower stops
- **WHEN** one follower stops and is still in the list of the coordinator
- **THEN** reads succeed

#### Scenario: Two replicas down
- **WHEN** only one replica of the shard answers
- **THEN** the read fails with HTTP 503

### Requirement: An empty follower does not answer reads
A follower that starts with no stored data SHALL answer reads with an error
until it has all entries up to the last offset of the leader, also after a
restart before it has caught up.

#### Scenario: Follower lost its disk
- **WHEN** a follower restarts with an empty disk and a read asks it before it has caught up
- **THEN** it answers with an error and the coordinator uses the third replica

#### Scenario: Restart before catching up
- **WHEN** a follower that started with an empty disk restarts before it has caught up, and a read asks it
- **THEN** it answers with an error and the coordinator uses the third replica
