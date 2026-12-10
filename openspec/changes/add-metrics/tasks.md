## 1. Before code

- [x] 1.1 Answer the Open Questions of design.md and update the specs and tasks; verify no open question remains
- [x] 1.2 Reword the rules of `add-structured-logging` to "every log line" (spec and design); verify a metric line does not break them

## 2. Writer

- [x] 2.1 Add `src/capstone/observability/metrics.py` that writes an EMF line from a namespace, dimensions, and metric values; verify a test that the line parses as JSON, has `_aws.Timestamp`, and every metric and dimension name is a root member
- [x] 2.2 Add the ASGI middleware for the record operations; verify tests for 200, 404 (`Errors` 0), 503 (`Errors` 1), an unhandled exception (500, raised again), and no line for `/fetch`, `/health`, and an unknown path
- [x] 2.3 Include the middleware in the coordinator and the shard with their operations and `role`; verify a test with a real request to each

## 3. Periodic line

- [x] 3.1 Add the periodic task with `Heartbeat` and, on a shard, `Rows`; verify a test with a short interval that an idle node writes lines and `Rows` follows the stored rows
- [x] 3.2 Add `ReplicationLag` on a leader; verify tests for a follower behind by a known number of entries and for no known follower
- [x] 3.3 Write `QuorumFailures` where `QUORUM_FAILED` is logged and `ReadRepairs` in the read repair; verify a test for each

## 4. Deploy

- [x] 4.1 Give every replica `SHARD_NAME` in `iac/app.yaml`, and make a node with a role stop at start-up without it; verify `cfn-lint` passes and a test for the missing name
- [ ] 4.2 After deploy, open CloudWatch Metrics, namespace `Capstone`; verify `Heartbeat` of every node and `Latency` p99 of the coordinator after a few requests
