# benchmark Specification

## Purpose
Defines a repeatable load test of the store, so that results from different
milestones can be compared.

## Requirements

### Requirement: Dataset
Before a run the benchmark SHALL load 10 000 records of about 1 KB each
(10 fields of 100 bytes).

#### Scenario: Load
- **WHEN** the load step finishes
- **THEN** all 10 000 records can be read from the store

### Requirement: Workloads
The benchmark SHALL provide workload A (50% read, 50% update) and workload B
(95% read, 5% update). Keys SHALL be chosen with a zipfian distribution.

#### Scenario: Workload B
- **WHEN** workload B runs
- **THEN** about 95% of the requests are reads and 5% are updates

#### Scenario: Hot keys
- **WHEN** a workload runs
- **THEN** a small set of keys receives much more requests than the rest

### Requirement: Load steps
Each workload SHALL run with 1, 10, 50, and 100 users, 3 minutes for each
step, with no pause between the requests of a user.

#### Scenario: Full run
- **WHEN** the benchmark runs in one environment
- **THEN** there are 8 results, one for each workload and step

### Requirement: Kept results
The benchmark SHALL be run locally and on AWS. The throughput, latency, and
failures of every run SHALL be kept in the repository, marked with the
environment.

#### Scenario: Compare with a later milestone
- **WHEN** the benchmark is run again in M3
- **THEN** each new result has an M2 result with the same environment, workload, and number of users
