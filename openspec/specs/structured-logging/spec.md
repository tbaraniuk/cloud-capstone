# structured-logging Specification

## Purpose

Makes every log line of the app machine-readable, so that CloudWatch Logs
Insights can filter and count it by field.

## Requirements

### Requirement: One JSON object per line
Each log record SHALL be written to stdout as one JSON object on one line. A
multi-line value, such as a traceback, SHALL stay inside a JSON string.

#### Scenario: Traceback
- **WHEN** code logs an exception with its traceback
- **THEN** stdout gets exactly one line, and the traceback is a string inside `details`

### Requirement: Fixed top-level fields
Every log line SHALL have the fields `timestamp`, `level`, `event`, and `details`,
and SHALL have no other field except `status` and `trace_id` (see below). A
metric line (see `metrics`) is not a log line: it is written without the logger
and has the fields of the CloudWatch Embedded Metric Format instead.
`timestamp` SHALL be the time in UTC in ISO 8601 format. `level` SHALL be a
standard level of Python `logging`: `DEBUG`, `INFO`, `WARNING`, `ERROR`, or
`CRITICAL`. `details` SHALL be a JSON object, empty when there is nothing to
add.

#### Scenario: A line
- **WHEN** code logs an event at level warning
- **THEN** the line has `timestamp` in UTC, `level` equal to `WARNING`, `event`, and `details`

### Requirement: Events are an enum
`event` SHALL be a value of a fixed set of events: `shard_registered`,
`shard_joined`, `table_created`, `report_failed`, `join_failed`,
`fetch_failed`, `catch_up_failed`, `catch_up_started`, `catch_up_finished`,
`snapshot_installed`, `follower_expired`, `request`, and `server`. A log call
of the app with a value outside the set SHALL be rejected.

#### Scenario: Unknown event
- **WHEN** code logs an event that is not in the set
- **THEN** no line with that event is written and the call fails

### Requirement: Lines of uvicorn and libraries
A record that has no event, such as a start-up line of uvicorn or a warning of
a library, SHALL be written with `event` equal to `server` and its text in the
field `details.message`. Every line on stdout and stderr of the server process SHALL be
a JSON line.

#### Scenario: Start-up line
- **WHEN** uvicorn writes "Application startup complete"
- **THEN** the line is JSON with `event` equal to `server`, `level` equal to `INFO`, and the text in `details.message`

### Requirement: Status of a request
A line about an HTTP request SHALL have `event` equal to `request` and the
top-level field `status`, the response status code. `method` and `path` SHALL
be in `details`. `status` SHALL NOT change `level`: the level is the one the
log call gave. A line that is not about a request SHALL NOT have `status`.

#### Scenario: Status and level are independent
- **WHEN** a request is answered with 404 and the log call gave level `INFO`
- **THEN** the line has `status` equal to 404 and `level` equal to `INFO`

#### Scenario: Warning without a request
- **WHEN** code logs a warning that is not about a request
- **THEN** the line has `level` equal to `WARNING` and no `status`

### Requirement: Details
A log call SHALL be able to add fields, such as `shard` or `offset`. They SHALL
be written inside `details`, never at the top level.

#### Scenario: Context
- **WHEN** a shard logs a failed fetch with the fields `shard` and `offset`
- **THEN** the line has `event`, `level`, `timestamp`, and `details` with `shard` and `offset`, and no top-level `shard` or `offset`

### Requirement: Trace of a request
The coordinator and the shards SHALL give each request they receive a
`trace_id` of 32 hex characters: the value of the `X-Trace-Id` header when the
request has one, a new value otherwise. They SHALL send the same value in the
`X-Trace-Id` header of each HTTP call they make to another service while they
handle that request. A line written while a request is handled SHALL have the
top-level field `trace_id`. A line written outside a request SHALL NOT have it.

#### Scenario: Same trace in two services
- **WHEN** the coordinator calls a shard while it handles a request
- **THEN** the line of the shard has the same `trace_id` as the line of the coordinator

#### Scenario: Concurrent requests
- **WHEN** the coordinator handles two requests at the same time
- **THEN** each line has the `trace_id` of its own request

#### Scenario: Access line
- **WHEN** a request is answered
- **THEN** its `event=request` line has `trace_id`

#### Scenario: Start-up line
- **WHEN** uvicorn writes a start-up line
- **THEN** the line has no `trace_id`
