## Why

M5 part 4 asks for actuator endpoints (`/health`) and an endpoint with the
build version on the coordinator and the shards. The ops agent and the
autoscaling of M5 also need to tell a running node from a node that can take
traffic.

## What Changes

- The coordinator and every shard answer three `GET` requests: `/health`,
  `/ready`, and `/version`.
- `/health` says the process is alive. `/ready` says the node can take
  traffic. `/version` says which build runs.
- The build version is the image tag. `iac/app.yaml` passes `ImageTag` to
  the containers as `BUILD_VERSION`.
- Out of scope: an ECS or Cloud Map health check that uses the endpoints.

## Capabilities

### New Capabilities

- `health-endpoints`: the three endpoints, what each answers, and when `/ready` fails.

### Modified Capabilities

None.

## Impact

- Code: a new module `src/capstone/observability/health.py`, small changes in
  `coordinator.py` and `shard.py`, and tests.
- Infrastructure: `BUILD_VERSION` in the three task definitions of `iac/app.yaml`.
