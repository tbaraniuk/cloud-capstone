## Purpose

Defines how a new shard is created at run time and how the coordinator reports
which shards have joined the ring.

## ADDED Requirements

### Requirement: Shards above the minimum start with no tasks
Every shard up to the maximum SHALL be in the IaC. The shards above the minimum
SHALL have the desired count 0 on their three services and run no tasks.

#### Scenario: Stack deployed
- **WHEN** the stack is deployed with the minimum 2 and the maximum 3
- **THEN** the services of shards 1 and 2 have the desired count 1, and the three services of shard 3 have the desired count 0

### Requirement: Scale out adds one shard
The executor, asked to add a shard, SHALL set the desired count of the three
services of the next shard from 0 to 1. Each new shard SHALL have one leader and
two followers, like the existing shards. The number of replicas of an existing
shard SHALL NOT change.

#### Scenario: Scale out from two to three shards
- **WHEN** the executor adds a shard with shards 1 and 2 running
- **THEN** the desired count of the services `shard-3-a` (leader), `shard-3-b` and `shard-3-c` (followers) becomes 1 and no stack is created or changed

#### Scenario: Repeated add
- **WHEN** the executor is asked to add a shard that is already running
- **THEN** nothing changes

### Requirement: Scale out condition
The alarm `capstone-coordinator-p99-latency` (the p99 of the coordinator above
the threshold for 3 one-minute periods in a row) SHALL start `add_shard` of the
executor when it goes to ALARM, through the SNS topic. The metric SHALL be the
p99, not CPU. The executor SHALL check the maximum, the minimum and the cooldown
as for any other caller, and SHALL write the result to the chat `ChatId`.

#### Scenario: Alarm adds a shard
- **WHEN** the p99 alarm goes to ALARM with two shards running and no change inside the cooldown
- **THEN** the executor adds the third shard

#### Scenario: Alarm at the maximum or in the cooldown
- **WHEN** the p99 alarm goes to ALARM with the maximum number of shards running, or inside the cooldown
- **THEN** nothing changes and the chat gets the reason

#### Scenario: Alarm returns to OK
- **WHEN** an alarm sends the state OK, or another alarm of the topic goes to ALARM
- **THEN** the executor changes nothing

#### Scenario: Repeated message
- **WHEN** SNS delivers the same message twice
- **THEN** the second one is refused by the cooldown and no second shard is added

### Requirement: Scale in condition
The alarm `capstone-coordinator-p99-quiet` (the p99 of the coordinator below
`QuietP99Ms` in every one of `QuietMinutes` one-minute periods) SHALL start
`remove_shard` of the executor when it goes to ALARM. A period without data
SHALL NOT count as low (`notBreaching`).

#### Scenario: Quiet period
- **WHEN** the p99 stays below the level for N minutes with three shards running
- **THEN** the executor removes the highest shard after the coordinator moved its keys

#### Scenario: A gap in the requests
- **WHEN** one minute of the N has no requests
- **THEN** the alarm does not go to ALARM

### Requirement: New shard joins the ring
A new shard SHALL join the ring in the same way as an existing one: its
leader reports its followers to the coordinator and asks to join, and the
coordinator moves the keys. No other call SHALL be needed.

#### Scenario: New shard becomes a member
- **WHEN** the three replicas of a new shard are running
- **THEN** the shard is a member of the ring and the rows that hash to it are on it

### Requirement: Coordinator reports joined shards
The coordinator SHALL expose an endpoint that returns the names of the shards
that have joined the ring.

#### Scenario: Two shards joined
- **WHEN** shards 1 and 2 have joined and shard 3 has not
- **THEN** the endpoint returns the names of shards 1 and 2 only
