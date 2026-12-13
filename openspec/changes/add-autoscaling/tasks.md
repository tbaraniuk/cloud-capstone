## 1. Shards from a parameter

- [x] 1.1 Check that `aws cloudformation package` rewrites `TemplateURL` inside `Fn::ForEach` to the S3 URL; verify the packaged template has it
- [x] 1.2 Replace the six hand-written replica stacks in `iac/app.yaml` with `ShardIds` (`1,2,3`) and `Fn::ForEach`, pass `ShardIds` from `iac/root.yaml`, and add the desired-count parameter to `iac/replica.yaml` (1 for shards 1 and 2, 0 for shard 3); verify `cfn-lint` passes and the stack deploys with shards 1 and 2 running and the three services of shard 3 at 0 tasks
- [x] 1.3 Verify that setting the desired count of `shard-3-a`, `shard-3-b`, `shard-3-c` from 0 to 1 starts their tasks and the new shard joins the ring

## 2. Coordinator

- [x] 2.1 Add `GET /get-shards`, the endpoint that returns the shards that have joined the ring; verify with a test that a registered shard is listed and an unregistered one is not

## 3. Executor

- [x] 3.1 Write `add_shard` of the executor: set the desired count of the three services of the next shard from 0 to 1 with `UpdateService`; verify with a test that a repeated call changes nothing

## 4. Template

- [x] 4.1 Add `iac/autoscaling.yaml`: the executor function in the private subnet of the coordinator, its role and its security group (the coordinator security group accepts it on port 8080); verify `cfn-lint` passes
- [x] 4.1a Add the quiet alarm to `iac/monitoring.yaml`, the subscription and the permission for SNS to `iac/autoscaling.yaml`, and `QuietMinutes`, `QuietP99Ms` and the topic ARN to `iac/root.yaml`; verify `cfn-lint` passes
- [x] 4.1b Make `executor_handler` read the SNS message of an alarm; verify with tests: ALARM adds, quiet ALARM removes, OK and other alarms are ignored, the maximum and the cooldown refuse, a repeated message adds no second shard
- [ ] 4.2 Add the stack to `iac/root.yaml`. Deploy and verify the p99 alarm in ALARM makes the executor start shard 3 and the shard joins the ring (set the alarm state with `set-alarm-state` first, then with load)

## 5. Verify

- [ ] 5.1 Drive the load until the p99 alarm goes to ALARM; verify a third shard is created and joins the ring, and write down whether the p99 falls after the shard joined (the coordinator may be the limit, ADR-0014)
- [ ] 5.2 Deploy while shard 3 runs; verify that its tasks stop and that this is written in ADR-0014 as a known drawback
