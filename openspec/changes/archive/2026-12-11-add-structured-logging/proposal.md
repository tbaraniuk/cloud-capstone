## Why

The app writes free text through the `uvicorn.error` logger. CloudWatch Logs
Insights can not filter or count free text without regular expressions, and a
traceback splits into many events. A request also crosses services (the
coordinator, a shard, its followers), and its lines can not be tied together.

## What Changes

- Every log line of the coordinator and the shards is one JSON object
  (NDJSON) on stdout. The `awslogs` driver of the task already ships stdout
  to CloudWatch, so no agent and no IaC logging change is needed.
- A custom `logging.Formatter` in `src/capstone/observability/jsonlog.py` writes the line.
  Code logs through the normal `logger` calls.
- Every line has `timestamp`, `level` (`DEBUG`, `INFO`, `WARNING`, `ERROR`,
  `CRITICAL`), `event`, and `details`. `event` is a value of an `Event` enum,
  not a free string:
  `shard_registered`, `shard_joined`, `table_created`, `report_failed`,
  `join_failed`, `fetch_failed`, `catch_up_failed`, `catch_up_started`,
  `catch_up_finished`, `snapshot_installed`, `follower_expired`, `request`,
  `server`. `details` is one JSON object that holds everything else (shard,
  offset, error, traceback, method, path, message), so the top-level fields
  are fixed.
- A line about an HTTP request also has `status`, the response status code.
  `status` does not set the level: the code that logs picks the level.
- Every request gets a `trace_id`. A middleware in the coordinator and in the
  shards takes it from the `X-Trace-Id` header or creates it, and keeps it in
  a `contextvars` variable. The `httpx` clients send it on in the same
  header. A line written while a request is handled has `trace_id` at the top
  level.
- uvicorn is started with `--log-config`, so its own lines (start-up, access
  log) use the same formatter. A line without an event, such as a start-up
  line or a warning of a library, gets the event `server`, and its text goes
  to `details.message`.
- The four existing `logger.error` calls in `shard.py` become the events
  `report_failed`, `join_failed`, `fetch_failed`, and `catch_up_failed`. The
  other events are new log calls in `shard.py` and `coordinator.py`.

## Capabilities

### New Capabilities

- `structured-logging`: the format of a log line, its fields, the events, and the `trace_id`.

### Modified Capabilities

None.

## Impact

- Code: a new module `src/capstone/observability/jsonlog.py` with the formatter and the
  enum, and changes in `shard.py` and `coordinator.py` (middleware, `httpx`
  header, log calls).
- Config: a new `log_config.json`, copied into the image by the `Dockerfile`.
- Dependencies: none.
- Infrastructure: `--log-config` in the uvicorn commands of `iac/app.yaml`.
