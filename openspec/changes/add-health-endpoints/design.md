## Context

See proposal.md - Why. The data endpoints are one `POST` per operation
(ADR-0005). A shard has three states in which it must not take traffic: a
follower that has not caught up (it answers reads with 503), a leader that
catches up from followers (it rejects writes), and a leader that has not yet
joined the ring.

## Goals / Non-Goals

**Goals:** the endpoints of M5 part 4, and a `/ready` that agrees with what the
node really does.

**Non-Goals:** wiring the endpoints into ECS, Cloud Map, or alerts; checking
the health of other nodes from a node.

## Decisions

- **`GET`, not `POST`.** These endpoints change nothing and carry no body, and
  load balancers and ECS health checks use `GET`. The data endpoints stay
  `POST`.
- **`/health` is liveness only.** It answers 200 while the process runs and
  checks nothing else. A failed dependency must not make a node look dead.
  *Alternative:* check the shards from the coordinator. A restart of the
  coordinator does not help a down shard, so it would only hide the cause.
- **`/ready` mirrors the node's own refusal.** A shard is not ready in the
  same states in which it refuses requests: a follower with the
  `catching-up` marker, a leader in `catching_up`, a leader whose
  `/join-shard` has not finished. A shard without `ROLE` (M2) is always ready.
  The coordinator is ready when at least one shard is in the ring. Not ready
  is 503 with the reason.
- **Build version from `BUILD_VERSION`.** The value is the image tag, which
  the deploy already sets to the commit sha. Without the variable the answer
  is `unknown`. *Alternatives:* bake it into the image at build time (changes
  CI), or the version of `pyproject.toml` (does not name the commit).
- **One shared router.** `/health` and `/version` are the same in both
  services, so they live in `observability/health.py`. `/ready` differs, so
  each service defines its own.
