## 1. Endpoints

- [x] 1.1 Add `src/capstone/observability/health.py` with `/health` and `/version`, and include its router in the coordinator and the shard; verify tests that both answer 200, `/version` has the value of `BUILD_VERSION` and `unknown` without it, and `/health` of a shard that has not caught up answers 200
- [x] 1.2 Add `/ready` to the coordinator; verify tests for an empty ring (503) and one joined shard (200)
- [x] 1.3 Add `/ready` to the shard, with a `joined` flag set when `join` succeeds; verify tests for a follower that has not caught up and one that has, a leader before and after the join, and a leader that catches up

## 2. Deploy

- [x] 2.1 Add `BUILD_VERSION: !Ref ImageTag` to the coordinator and the two shard task definitions in `iac/app.yaml`; verify `cfn-lint` passes
- [x] 2.2 After deploy, call `/version` of a node from the client task; verify it returns the tag of the deploy
