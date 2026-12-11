## Context

See proposal.md - Why. The API is HTTP with JSON, one POST per operation
(ADR-0005). Shards keep records in memory only. The app stack does not
exist yet (`add-app-stack`).

## Goals / Non-Goals

**Goals:** meet the `benchmark` spec.

**Non-Goals:** CI/CD, autoscaling, YCSB workloads C to F.

## Decisions

- **Locust.** *Alternative:* YCSB; it needs a Java binding or a proxy for
  our API.
- **Operations:** read is `POST /read`; update is `POST /create` with a full
  record, because it overwrites.
- **Table:** `usertable` with partition key `id`.
- **Zipfian constant:** 0.99, the YCSB default. *Alternative:* uniform; it
  does not show hot keys.
- **Load again** after a shard restarts, because the records are lost.
- **AWS runner:** a one-off Fargate task (ECS) in the client security group,
  inside the VPC. It runs in the author's personal AWS account, not in the
  sandbox. The stack is deleted after the run.
- **Results from CloudWatch Logs.** Locust runs headless and prints its
  summary to stdout. Each run writes to its own log stream. The log group has
  a short retention. The numbers are copied into the repository with the task
  sizes. *Alternative:* S3; it needs one more resource and a task role.
- **Coordinator for the baseline:** one shared HTTP client with at most 20
  connections to the shards. *Alternative:* a new client for each request; it
  gave about 100 requests/s at every step from 10 users (see
  `docs/Benchmark.md`).
- **Compare only the same environment.** Local and AWS numbers differ in
  network and CPU.

## Risks / Trade-offs

- [The load generator saturates before the store] → Watch its CPU in each
  run.
- [Locally, Locust and the store share one CPU] → Local numbers are not
  compared with AWS numbers.
- [Task size may limit the AWS result] → Record the task sizes with the
  results.

## Open Questions

- Length of the warm-up, if any.
- Format and location of the result files.
