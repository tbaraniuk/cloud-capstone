## Purpose

Defines how the number of shards changes at run time: the endpoint that
Application Auto Scaling calls, how a new shard is created, and how the
coordinator reports which shards have joined the ring.

## ADDED Requirements

### Requirement: Shard count as a scalable target
The number of shards SHALL be registered as a scalable target of Application
Auto Scaling in the namespace `custom-resource`, with a minimum and a maximum
number of shards. The scaling policy SHALL NOT take the count outside these
limits.

#### Scenario: Target registered
- **WHEN** the stack is deployed
- **THEN** the scalable target exists with the minimum and the maximum, and the service-linked role for custom resources exists

### Requirement: Scale out condition
The scaling policy SHALL fire when the p99 alarm of the coordinator is in
`ALARM`.

#### Scenario: p99 alarm in ALARM
- **WHEN** the p99 alarm goes to `ALARM`
- **THEN** the policy fires and a shard is added

### Requirement: Scaling endpoint
The system SHALL expose `GET` and `PATCH` on `/scalableTargetDimensions/{id}`.
Calls SHALL be signed with SigV4. A call without a valid signature SHALL be
rejected.

#### Scenario: Unsigned call
- **WHEN** a client calls the endpoint without a valid signature
- **THEN** the call is rejected and the shards do not change

### Requirement: Status of the shard count
`GET` SHALL return `desiredCapacity` (the number of shards whose services have the desired count 1),
`actualCapacity` (the number of shards that have joined the ring), and
`scalingStatus`. `scalingStatus` SHALL be `InProgress` while the two numbers
differ and `Successful` when they are equal.

#### Scenario: Shard is being created
- **WHEN** a shard was started and has not joined the ring yet
- **THEN** `GET` returns `desiredCapacity` one higher than `actualCapacity` and `scalingStatus` `InProgress`

#### Scenario: Shard has joined
- **WHEN** the new shard has joined the ring
- **THEN** `GET` returns equal numbers and `scalingStatus` `Successful`

### Requirement: Scale out adds one shard
`PATCH` with a `desiredCapacity` higher than the current one SHALL set the
desired count of the three services of the next shard from 0 to 1. Each new
shard SHALL have one leader and two followers, like the existing shards. The
number of replicas of an existing shard SHALL NOT change.

#### Scenario: Scale out from two to three shards
- **WHEN** `PATCH` sets `desiredCapacity` to 3 with shards 1 and 2 running
- **THEN** the desired count of the services `shard-3-a` (leader), `shard-3-b` and `shard-3-c` (followers) becomes 1 and no stack is created or changed

#### Scenario: Repeated PATCH
- **WHEN** `PATCH` is called with the `desiredCapacity` that is already running
- **THEN** nothing changes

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
