# app-stack Specification

## Purpose

Defines how the coordinator and the shards are deployed to AWS from code,
how they reach each other, and what survives an update or a teardown.

## Requirements

### Requirement: Deploy from code
The system SHALL be deployable from the repository alone: a published image,
then the root stack with its tag. It SHALL run one coordinator and two
shards of three replicas each, every process as its own ECS service with one
Fargate task in the private subnet, with no public IP.

#### Scenario: Fresh deploy
- **WHEN** the image is published and the root stack is deployed with its tag
- **THEN** one coordinator and six replicas run, and both shards are registered

#### Scenario: New version
- **WHEN** the root stack is deployed with a new image tag
- **THEN** every task is replaced by one that runs the new image, the old task stops before the new one starts, and each service keeps its name, and the new replica task catches up from its leader

### Requirement: Stable addresses
The coordinator and each shard SHALL be reachable inside the VPC at a DNS
name that does not change, whatever the IP address of its task is.

#### Scenario: Shard task replaced
- **WHEN** a shard task stops and ECS starts a new one
- **THEN** the new task registers with the same name and the set of registered shards does not change

### Requirement: Restricted access
The coordinator SHALL accept requests only from the shards and from clients
in the client security group. A shard SHALL accept requests only from the
coordinator. No task SHALL accept a connection from the internet. A shell in
a task SHALL be possible only through ECS Exec.

#### Scenario: Client calls a shard
- **WHEN** a client in the client security group connects to the service port of a shard
- **THEN** the connection is not established

#### Scenario: Shell in a task
- **WHEN** an authorised user opens a shell in the coordinator task with ECS Exec
- **THEN** the shell opens, and no task has an SSH port open

### Requirement: Coordinator state survives a restart
Table definitions and shard addresses SHALL survive the replacement of the
coordinator task.

#### Scenario: Coordinator task replaced
- **WHEN** a table is registered and the coordinator task is then stopped and replaced
- **THEN** the table is still registered and no shard has to register again

### Requirement: Full teardown
Deleting the root stack SHALL remove every resource it created, including
the file system of the coordinator. The published image is not part of the
stack.

#### Scenario: Delete and recreate
- **WHEN** the root stack is deleted and deployed again
- **THEN** the deploy succeeds with no manual cleanup, and no table or record from before exists

### Requirement: Client task
The system SHALL provide a task definition for a client that runs in the
private subnet in the client security group and reaches the coordinator by
its DNS name. It SHALL not run until a user starts it.

#### Scenario: Request from the client task
- **WHEN** a user starts the client task and sends a request to the coordinator name
- **THEN** the coordinator answers
