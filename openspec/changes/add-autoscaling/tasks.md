## 1. Shards from a parameter

- [x] 1.1 Check that `aws cloudformation package` rewrites `TemplateURL` inside `Fn::ForEach` to the S3 URL; verify the packaged template has it
- [x] 1.2 Replace the six hand-written replica stacks in `iac/app.yaml` with `ShardIds` (`1,2,3`) and `Fn::ForEach`, pass `ShardIds` from `iac/root.yaml`, and add the desired-count parameter to `iac/replica.yaml` (1 for shards 1 and 2, 0 for shard 3); verify `cfn-lint` passes and the stack deploys with shards 1 and 2 running and the three services of shard 3 at 0 tasks
- [x] 1.3 Verify that setting the desired count of `shard-3-a`, `shard-3-b`, `shard-3-c` from 0 to 1 starts their tasks and the new shard joins the ring

## 2. Coordinator

- [x] 2.1 Add `GET /get-shards`, the endpoint that returns the shards that have joined the ring; verify with a test that a registered shard is listed and an unregistered one is not

## 3. Scaling endpoint

- [x] 3.1 Write the Lambda function for `GET`: `desiredCapacity`, `actualCapacity`, `scalingStatus`; verify with a test for `InProgress` and `Successful`
- [x] 3.2 Write the Lambda function for `PATCH`: set the desired count of the three services of the next shard from 0 to 1 with `UpdateService`; verify with a test that a repeated call changes nothing

## 4. Scaling policy

- [x] 4.1 Add `iac/autoscaling.yaml`: the API Gateway endpoint with SigV4, the scalable target with the minimum and the maximum, and the step scaling policy; the Lambda functions run in the private subnet of the coordinator and its security group accepts them on port 8080; verify `cfn-lint` passes
- [ ] 4.2 Add the stack to `iac/root.yaml` and the policy as an action of the p99 alarm in `iac/monitoring.yaml`. Deploy, verify `GET` returns `actualCapacity` from the coordinator, and measure how often AWS calls `GET`, what it does while the status is `InProgress`, the timeout of a call, whether it limits `desiredCapacity`, how it reacts to an error or to `Failed`, the time from `PATCH` to a joined shard, and whether the alarm calls the policy again while in `ALARM`; set `Cooldown` from it and verify the results are written down

## 5. Verify

- [ ] 5.1 Run the benchmark until the p99 alarm fires; verify a third shard is created, joins the ring, and `scalingStatus` returns to `Successful`; write down whether the p99 falls after the shard joined (the coordinator may be the limit, ADR-0014)
- [ ] 5.2 Call the endpoint without a signature; verify it is rejected
- [ ] 5.3 Deploy while shard 3 runs; verify that its tasks stop and that this is written in ADR-0014 as a known drawback
