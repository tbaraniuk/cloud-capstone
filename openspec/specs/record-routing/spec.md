# record-routing Specification

## Purpose
Defines the client-facing record operations of the coordinator, `Exists`,
`Create`, `Read`, and `Delete`, and how each is routed to the shard that
owns the record's key.

## Requirements

### Requirement: Records are documents with key attributes
A client SHALL send a record as a structured document with named
attributes. The coordinator SHALL take the partition key (and the sort key
when the table defines one) from the attributes named in the table
definition. Key attribute values SHALL be strings.

#### Scenario: Key attribute missing
- **WHEN** a client sends a record without the partition key attribute of its table, or without the sort key attribute when the table has one
- **THEN** the call fails with HTTP 400 and nothing is stored

#### Scenario: Key attribute is not a string
- **WHEN** a client sends a record whose key attribute is a number or another non-string value
- **THEN** the call fails with HTTP 400

#### Scenario: Unknown table
- **WHEN** a client sends any record request for a table that is not registered
- **THEN** the call fails with HTTP 404

### Requirement: Create a record
The coordinator SHALL store the record on the shard that owns its
partition key. A record is identified by its table and its key (partition
key, plus sort key if defined). Creating a record with an existing
identity SHALL replace the stored record.

#### Scenario: Create a new record
- **WHEN** a client creates record `{user_id: "42", name: "Ann"}` in table `users`
- **THEN** the call succeeds and exactly one shard, the owner of `users` + `42`, holds the record

#### Scenario: Replace an existing record
- **WHEN** a client creates a record with the same key as a stored record
- **THEN** the call succeeds and a later read returns the new record

#### Scenario: Same key in different tables
- **WHEN** records with the same partition key value are created in two different tables
- **THEN** they are stored as two separate records and do not overwrite each other

### Requirement: Read a record
The coordinator SHALL return the stored record for a given key by asking
the owner shard.

#### Scenario: Record exists
- **WHEN** a client reads the key of a stored record
- **THEN** the call returns the record as it was stored

#### Scenario: Record does not exist
- **WHEN** a client reads a key that is not stored
- **THEN** the call fails with HTTP 404

### Requirement: Check that a record exists
The coordinator SHALL tell a client whether a record with a given key
exists, without returning the record.

#### Scenario: Present
- **WHEN** a client checks a key of a stored record
- **THEN** the answer is true

#### Scenario: Absent
- **WHEN** a client checks a key that is not stored
- **THEN** the answer is false and the call succeeds

### Requirement: Delete a record
The coordinator SHALL remove the record with a given key from the owner
shard.

#### Scenario: Delete a stored record
- **WHEN** a client deletes the key of a stored record
- **THEN** the call succeeds and a later read of the key fails with HTTP 404

#### Scenario: Delete a missing record
- **WHEN** a client deletes a key that is not stored
- **THEN** the call succeeds and nothing changes

### Requirement: Shard failure is reported
When the owner shard cannot be reached, the coordinator SHALL fail the
request with HTTP 503 and SHALL NOT send the request to another shard.

#### Scenario: Owner shard down
- **WHEN** a client reads a key whose owner shard does not answer
- **THEN** the call fails with HTTP 503
