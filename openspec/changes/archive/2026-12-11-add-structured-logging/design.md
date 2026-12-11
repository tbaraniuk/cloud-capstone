## Context

See proposal.md - Why. The only log calls are four `logger.error` in
`shard.py`, on the `uvicorn.error` logger. The task definitions already use the
`awslogs` driver (`iac/app.yaml`), which ships stdout to `/capstone/app`.
CloudWatch Logs Insights reads the fields of a JSON line by itself.

## Goals / Non-Goals

**Goals:** one JSON line per record, fixed required fields, a closed set of
events, a status field for requests, and a `trace_id` that ties the lines of
one request in all services.

**Non-Goals:** metric lines (`add-metrics` writes them without the logger), a log shipping agent, FireLens, metric filters, dashboards, log
retention, spans, and exporting traces (no OpenTelemetry, no X-Ray).

## Decisions

- **A custom `logging.Formatter` (about ten lines, standard library).** Code
  keeps using `logger.warning(Event.X, extra={...})`. *Alternative:*
  `python-json-logger`, which adds a dependency for what `json.dumps` does.
- **One `details` object for everything else.** The top level is fixed
  (`timestamp`, `level`, `event`, `details`, and `status` for requests), so a
  new piece of context never changes the schema. The log call passes it as
  `extra={"details": {...}}`. Insights reads it as `details.shard`.
  `status` stays at the top level because it is the main field to filter on.
  *Alternative:* extra fields at the top level, where a name can collide with
  a required field or with an attribute of `LogRecord`.
- **`Event` is a `StrEnum`.** The log call takes the enum member, and the
  formatter writes its value. A string outside the enum is rejected by the
  formatter. *Alternative:* string constants, which the type checker and the
  reader can not tell from any other string.
- **The events and their levels.**

  | Event | Where | Level |
  |---|---|---|
  | `shard_registered` | coordinator, `/register-shard` | INFO |
  | `shard_joined` | coordinator, `/join-shard` | INFO |
  | `table_created` | coordinator, `/create-table` | INFO |
  | `report_failed` | shard, `report()` | ERROR |
  | `join_failed` | shard, `join()` | ERROR |
  | `fetch_failed` | shard, `follow()` | ERROR |
  | `catch_up_failed` | shard, `catch_up()` | ERROR |
  | `catch_up_started`, `catch_up_finished` | shard | INFO |
  | `snapshot_installed` | shard, `install_snapshot()` | INFO |
  | `follower_expired` | shard, `expire_followers()` | WARNING |
  | `request` | the access line of uvicorn | INFO |
  | `server` | any record without an event | any |
- **`timestamp` is ISO 8601 in UTC**, from `record.created`. The full name
  `timestamp` is used, not `ts`.
- **`level` is any standard level of Python `logging`:** `DEBUG`, `INFO`,
  `WARNING`, `ERROR`, `CRITICAL`.
- **Level is set by the log call, not by `status`.** A `WARNING` can come from
  a failing library or an odd state with no request at all, and a 404 can be
  normal. `status` is only a field to filter on.
- **uvicorn starts with `--log-config log_config.json`.** The file is a
  `dictConfig` (uvicorn loads `.json` through `logging.config.dictConfig`). It
  gives the loggers `uvicorn`, `uvicorn.error`, `uvicorn.access`, and the app
  logger the same stdout handler and our formatter, named by `"()"`. So every
  line of the process is JSON. *Alternative:* a handler added by the app code,
  which uvicorn replaces at start and which leaves its own lines as text.
- **The access log is the request line.** The formatter reads the arguments of
  an `uvicorn.access` record (client, method, path, version, status code) and
  writes `event=request`, `status`, and `details.method`, `details.path`. No
  `--no-access-log`. Uvicorn logs it at `INFO`, so the level of a request line
  is always `INFO`. An error is logged by the code with its own event.
- **A record without an event gets `server`.** The text goes to `details.message`. The
  enum stays closed, and start-up lines and warnings of libraries have a place.
  *Alternative:* an event for every uvicorn message, which is long and gains
  nothing.
- **`trace_id` is kept in a `contextvars` variable.** A pure ASGI middleware in
  the coordinator and in each shard takes it from the `X-Trace-Id` header or
  creates it (`uuid4().hex`, 32 hex characters) and sets the variable. Each
  `httpx` client has a request hook that adds the header from the variable.
  The formatter reads the variable and writes `trace_id` at the top level; it
  leaves it out when the variable is not set. `contextvars` gives every
  asyncio task its own value, so concurrent requests do not mix.
  *Alternative:* OpenTelemetry with the FastAPI and `httpx` instrumentations,
  which gives the standard `traceparent` header and spans and can be exported
  to X-Ray later, but adds three dependencies, and its spans would not be used.

## Risks / Trade-offs

- The access line is written by uvicorn while it sends the response, which
  should be inside the middleware, but it is not certain → check with a real
  request that it has `trace_id`; if not, set the variable in the ASGI
  server entry point instead.
- A formatter that reads the arguments of the access record depends on their
  order in uvicorn → a test with a real uvicorn access record, so an upgrade
  that changes it fails the test.
- Every `httpx.AsyncClient` of the app needs the hook; a client without it
  breaks the trace silently → one function that makes the clients, and a test
  that the header reaches a shard.
- All lines of a library become `server` with a free `details.message` → they can be
  filtered by `level`, but not counted by kind.
- Names inside `details` are free-form and can drift → keep them in the call
  sites reviewed together.
