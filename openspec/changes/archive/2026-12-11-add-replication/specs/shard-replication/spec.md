## Purpose

Defines how the leader of a shard replicates writes to two followers and how
a replica recovers, so that a confirmed write is not lost.

## ADDED Requirements

### Requirement: Static leader with two followers
Each shard SHALL have one leader, fixed by configuration, and at most two
followers. A follower SHALL send requests to the leader to get the entries
after its last offset. No other replica SHALL become leader.

#### Scenario: Follower starts
- **WHEN** a follower starts with the address of its leader
- **THEN** it requests and receives the entries it does not have

#### Scenario: Third follower
- **WHEN** a third follower sends a request while two are known
- **THEN** the leader rejects it

#### Scenario: Leader down
- **WHEN** the leader stops
- **THEN** writes to the shard fail and no follower becomes leader

### Requirement: Liveness of followers
The leader SHALL hold a request of a follower while it has no new entries,
and answer without entries after a time, so the request works as a
heartbeat. It SHALL remove a follower that sends no request for longer than a
timeout. A follower SHALL send the next request as soon as it gets an answer,
or after a timeout without one.

#### Scenario: Follower stops
- **WHEN** a follower stays stopped longer than the timeout
- **THEN** it is removed from the follower list

#### Scenario: Leader restarts
- **WHEN** the leader restarts and has an empty follower list
- **THEN** the running followers fill it again with their next requests

### Requirement: Writes wait for two replicas
Only the leader SHALL accept a write. It SHALL append the entry to its log
and `fsync` it before it sends it, and SHALL answer success only after two replicas, itself
included, have the entry on disk. The leader SHALL learn that a follower has
an entry from the offset in its next request. It SHALL count only the
followers that the coordinator has accepted in its list. After a timeout it SHALL answer an error and
keep the entry.

#### Scenario: One follower down
- **WHEN** a client writes while one follower is stopped
- **THEN** the write succeeds

#### Scenario: Two followers down
- **WHEN** a client writes while both followers are stopped
- **THEN** the write fails with an error, and the followers receive the entry after they return

#### Scenario: Follower not accepted by the coordinator
- **WHEN** besides the leader only a follower that the coordinator has not accepted yet has the entry
- **THEN** the write is not confirmed

#### Scenario: Write sent to a follower
- **WHEN** a follower receives a write
- **THEN** it rejects it and stores nothing

### Requirement: Same order on every replica
Entries of a shard SHALL have consecutive offsets given by the leader. A
leader SHALL answer a request with the entries right after the offset in it.
A replica SHALL apply an entry as soon as it is in its log. A follower SHALL
store an answer only if its offsets start right after its own and have no
gaps.

#### Scenario: Concurrent writes
- **WHEN** many writes of the same key arrive at the same time
- **THEN** all replicas end with the same value

#### Scenario: Follower is behind the leader
- **WHEN** a follower requests entries after an offset lower than the leader's last offset
- **THEN** the leader sends the entries after that offset, and no others

#### Scenario: Answer with a gap
- **WHEN** a follower gets an answer whose first offset is not its own offset + 1, or whose offsets have a gap
- **THEN** it stores nothing from that answer and sends the request again

### Requirement: Confirmed writes survive
A write that was answered with success SHALL still be present after any
replica restarts with its disk.

#### Scenario: Whole shard restarts
- **WHEN** the processes of all three replicas restart with their disks after confirmed writes
- **THEN** all those writes can be read

#### Scenario: One task replaced
- **WHEN** the task of one replica is replaced after confirmed writes
- **THEN** all those writes can be read, and the new replica catches up from an empty disk

### Requirement: A restarted replica gets only what it missed
A replica SHALL restore its rows from its own disk and then receive only the
entries after its last offset. If the leader no longer has them, it SHALL
answer that a snapshot is needed, and the replica SHALL fetch the snapshot first. Offsets SHALL NOT start again after a snapshot.

#### Scenario: Short outage
- **WHEN** a follower process restarts with its disk after missing a few entries that the leader still has
- **THEN** only those entries are sent to it

#### Scenario: Long outage
- **WHEN** a follower needs entries that the leader already deleted
- **THEN** it receives the snapshot and then the entries after it

#### Scenario: Unfinished last line
- **WHEN** a replica starts with an unfinished last line in its log
- **THEN** it removes that line and starts

#### Scenario: Damaged line
- **WHEN** a replica starts with any other damaged line in its log
- **THEN** it stops with an error

### Requirement: A leader with an empty disk catches up first
A leader that starts with no snapshot and no log entries SHALL reject writes
until it has a request from both followers. It SHALL then get the snapshot
and the entries from the follower with the greater offset, and continue the
offsets after them. A leader that gets a request with an offset greater than
its own SHALL reject writes and catch up in the same way.

#### Scenario: Leader disk lost
- **WHEN** the leader starts with an empty disk after confirmed writes
- **THEN** it accepts writes only after it has all those writes, and new entries get offsets after them

#### Scenario: Leader disk lost and a follower down
- **WHEN** the leader starts with an empty disk while one follower is stopped
- **THEN** writes fail until that follower returns
