## Why

[ADR-0018](../../../adrs/0018-rebalancing.md) decided how the keys move when a
shard joins or leaves, and the code follows it. The main spec of
`shard-membership` still says that registration moves the rows and answers
after the move, and `add-ops-agent` depends on a rebalancing change that adds
`/leave-shard`.

## What Changes

- Join is a background task of the coordinator: `/join-shard` answers at once,
  and `GET /join-status/{name}` returns `idle`, `running`, `done` or `failed`
  with the reason. The shard polls the status and asks again after `failed` or
  `idle`.
- While the rows move, writes wait and reads continue from the old ring.
- `/leave-shard` moves the keys of the leaving shard to the others before it
  answers.
- `/register-shard` only stores the report of a shard. It does not move rows.

## Capabilities

### New Capabilities

### Modified Capabilities

- `shard-membership`: registration is split from join; join is a background
  task with a status; leave is added; reads continue and writes wait while the
  rows move.
- `health-endpoints`: a leader is ready after its join has finished, not after
  a request has returned.

## Impact

- Code is done: `coordinator.py` (`add_shard`, `remove_shard`, `/join-status`,
  `write_gate`) and `shard.py` (`join`).
- Docs: ADR-0014, `add-autoscaling/design.md`, `docs/defense/M2.md`, `M3.md`.
- `add-ops-agent` depends on this change for `/leave-shard`.
