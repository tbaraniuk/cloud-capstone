## Purpose

Defines how the coordinator and the shards are deployed to AWS from code,
how they reach each other, and what survives an update or a teardown.

## ADDED Requirements

### Requirement: Deploy from code
The system SHALL be deployable from the repository alone: a published image,
then the root stack with its tag. It SHALL run one coordinator and two
shards, each on its own instance in the private subnet, with no public IP.

#### Scenario: Fresh deploy
- **WHEN** the image is published and the root stack is deployed with its tag
- **THEN** one coordinator and two shards run, and both shards are registered

#### Scenario: New version
- **WHEN** an instance is updated to a new image tag
- **THEN** the old container stops before the new one starts, and the instance keeps its address

### Requirement: Stable addresses
The coordinator and each shard SHALL be reachable inside the VPC at an
address that does not change.

#### Scenario: Shard restarted
- **WHEN** a shard container or its instance restarts
- **THEN** it registers with the same address and the set of registered shards does not change

### Requirement: Restricted access
The coordinator SHALL accept requests only from the shards and from clients
in the client security group. A shard SHALL accept requests only from the
coordinator. SSH to the coordinator and the shards SHALL be possible only
through the bastion.

#### Scenario: Client calls a shard
- **WHEN** a client in the client security group connects to the service port of a shard
- **THEN** the connection is not established

### Requirement: Coordinator state survives a restart
Table definitions and shard addresses SHALL survive a restart of the
coordinator container or instance.

#### Scenario: Coordinator restarted
- **WHEN** a table is registered and the coordinator is then restarted
- **THEN** the table is still registered and no shard has to register again

### Requirement: Full teardown
Deleting the root stack SHALL remove every resource it created, including
the coordinator disk. The published image is not part of the stack.

#### Scenario: Delete and recreate
- **WHEN** the root stack is deleted and deployed again
- **THEN** the deploy succeeds with no manual cleanup, and no table or record from before exists
