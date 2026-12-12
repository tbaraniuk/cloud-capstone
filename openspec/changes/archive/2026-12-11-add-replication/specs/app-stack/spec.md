## MODIFIED Requirements

### Requirement: Deploy from code
The system SHALL be deployable from the repository alone: a published image,
then the root stack with its tag. It SHALL run one coordinator and two shards
of three replicas each, every process in its own task in the private
subnet, with no public IP.

#### Scenario: Fresh deploy
- **WHEN** the image is published and the root stack is deployed with its tag
- **THEN** one coordinator and six replicas run, and both shards are registered

#### Scenario: New version
- **WHEN** a replica is updated to a new image tag
- **THEN** the old task stops before the new one starts, and the new task registers with the same name; its disk is empty and it catches up from the leader

### Requirement: Stable addresses
The coordinator and each replica SHALL be reachable inside the VPC at an
address that does not change.

#### Scenario: Replica restarted
- **WHEN** a replica task is replaced
- **THEN** it rejoins its shard under the same name and catches up from the leader

### Requirement: Restricted access
The coordinator SHALL accept requests only from the shards and from clients
in the client security group. A replica SHALL accept requests only from the
coordinator and from the replicas. No task SHALL accept a connection from the
internet. A shell in a task SHALL be possible only through ECS Exec.

#### Scenario: Client calls a shard
- **WHEN** a client in the client security group connects to the service port of a replica
- **THEN** the connection is not established
