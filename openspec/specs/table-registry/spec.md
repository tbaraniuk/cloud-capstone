# table-registry Specification

## Purpose
Lets a client define named tables on the coordinator, each with a
partition key attribute and an optional sort key attribute, so that
records can be validated and routed by their key (ADR-0006).

## Requirements

### Requirement: Register a table
The coordinator SHALL accept a table definition with a unique table name,
the name of the partition key attribute, and optionally the name of the
sort key attribute. Several tables MAY exist at the same time.

#### Scenario: Register a table with a partition key only
- **WHEN** a client registers table `users` with partition key `user_id`
- **THEN** the call succeeds and `users` is a known table without a sort key

#### Scenario: Register a table with a partition key and a sort key
- **WHEN** a client registers table `orders` with partition key `user_id` and sort key `created_at`
- **THEN** the call succeeds and `orders` is a known table with a sort key

#### Scenario: Table name already exists
- **WHEN** a client registers a table whose name is already registered
- **THEN** the call fails with HTTP 409 and the existing definition is unchanged

#### Scenario: Invalid definition
- **WHEN** a client registers a table with an empty name, an empty partition key name, or a sort key name equal to the partition key name
- **THEN** the call fails with HTTP 400 and no table is created

### Requirement: Table definitions survive a coordinator restart
The coordinator SHALL persist every registered table definition so that
the definitions are available again after the coordinator process restarts.

#### Scenario: Restart
- **WHEN** the coordinator is restarted after table `users` was registered
- **THEN** `users` is still a known table and records of `users` can be written without registering it again

#### Scenario: Failed persistence
- **WHEN** the definition cannot be written to storage during registration
- **THEN** the call fails and the table is not registered
