## 1. Formatter and events

- [x] 1.1 Add `src/capstone/observability/jsonlog.py` with the `Event` enum (13 events) and the JSON formatter; verify tests for the fixed top-level fields, the five levels, one line for a traceback, the UTC `timestamp`, extra fields written only inside `details`, rejection of an unknown event, and `event=server` with `details.message` for a record without an event
- [x] 1.2 Move the four `logger.error` calls in `shard.py` to `report_failed`, `join_failed`, `fetch_failed`, and `catch_up_failed`; verify a test that a failed fetch writes one line with `event=fetch_failed`, `level=ERROR`, and the error in `details`
- [x] 1.3 Add the log calls for `shard_registered`, `shard_joined`, `table_created` (coordinator), `catch_up_started`, `catch_up_finished`, `snapshot_installed`, and `follower_expired` (shard), each at the level of the table in design.md; verify a test for each that the call writes one line with its event and level

## 2. Trace

- [x] 2.1 Add a pure ASGI middleware to the coordinator and the shard that sets a `contextvars` variable from the `X-Trace-Id` header or a new `uuid4().hex`, and one function that makes the `httpx` clients with a request hook that sends the header; verify a test with a coordinator and a shard shows one `trace_id` in a line of each, and a test that two concurrent requests keep their own `trace_id`
- [x] 2.2 Make the formatter write `trace_id` at the top level and leave it out when the variable is not set; verify tests with and without a request

## 3. Uvicorn

- [x] 3.1 Write `log_config.json` (the formatter on `uvicorn`, `uvicorn.error`, `uvicorn.access`, and the app logger), copy it in the `Dockerfile`, and add `--log-config` to the uvicorn commands in `iac/app.yaml`; verify `cfn-lint` passes
- [x] 3.2 Make the formatter write the access record as `event=request` with `status` and `details.method`, `details.path`; verify a test with a real `uvicorn.access` record for 200, 404, and 503 (`status` in each line, `level` unchanged)

## 4. Verify

- [x] 4.1 Run a coordinator and a shard locally with `--log-config` and call them; verify that every line on stdout and stderr, start-up lines included, parses with `json.loads`, and that the `event=request` lines of both services have the same `trace_id`
- [ ] 4.2 After deploy, run a Logs Insights query `filter trace_id = "<id>" | sort timestamp` on `/capstone/app`; verify it returns the lines of one request from the coordinator and the shards, without a regular expression
