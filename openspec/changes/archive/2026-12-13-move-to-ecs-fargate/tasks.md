## 1. Account check

- [x] 1.1 Check that the account allows ECS, EFS, Cloud Map, and creating the two roles in eu-north-1; record the commands and results in `docs/`
- [ ] 1.2 Extend the policies of the CI user with ECS, EFS, Cloud Map, CloudWatch Logs, `iam:PassRole`, and `iam:CreateServiceLinkedRole` (the account has no `AWSServiceRoleForECS` yet); verify with a read call of each service using the CI profile

## 2. Templates

- [x] 2.1 In `iac/app.yaml`, replace the instances, the bastion, and the SSH rules with the cluster, the log group, the execution role, and the task role; verify `cfn-lint` passes
- [x] 2.2 Add the EFS file system, its mount target, the NFS security group rule, and the coordinator access point; verify `cfn-lint` passes
- [x] 2.3 Add the Cloud Map namespace and one service for each of the coordinator, shard-1, and shard-2; verify `cfn-lint` passes
- [x] 2.4 Add the coordinator task definition (EFS volume at `/data`) and service (`enableExecuteCommand`, `minimumHealthyPercent: 0`, `maximumPercent: 100`); verify `cfn-lint` passes
- [x] 2.5 Add the task definitions and services of the two shards with `COORDINATOR_URL` and `SHARD_ADDRESS` as DNS names; verify `cfn-lint` passes
- [x] 2.6 Add the client task definition and rename the bastion security group to the client security group; verify `cfn-lint` passes
- [x] 2.7 Remove `KeyName` and `SshCidr` from `iac/root.yaml` and `iac/app.yaml`, and output the cluster name and the client security group; verify `cfn-lint` passes
- [x] 2.8 Change the default `CoordinatorUrl` in `iac/benchmark.yaml` to the DNS name of the coordinator; verify `cfn-lint` passes
- [x] 2.9 Enable the deployment circuit breaker on the three services, so a task that cannot start fails the deploy in minutes; verify `cfn-lint` passes

## 3. Deploy workflow

- [ ] 3.1 In `.github/workflows/deploy.yml`, drop `KEY_NAME` and `SSH_CIDR` and pass `github.sha` as `ImageTag` on every run; verify a run from GitHub deploys the root stack
- [x] 3.2 Delete the variables `KEY_NAME` and `SSH_CIDR` from the repository; verify `gh variable list` does not show them
- [ ] 3.3 Name the template bucket after the account ID, because bucket names are global; verify the first deploy no longer fails at `mb`
- [x] 3.4 Delete a stack left in `ROLLBACK_COMPLETE` or `CREATE_FAILED` when the deploy fails; verify the workflow YAML parses

## 4. Verification

- [x] 4.1 Verify one coordinator task and two shard tasks run, and both shards are registered
- [x] 4.2 Start the client task, open a shell with ECS Exec, register a table, and create and read records; verify both shards hold records
- [x] 4.3 From the client task, connect to the service port of a shard; verify the connection is not established
- [ ] 4.4 Stop the coordinator task; verify ECS starts a new one, the table remains, and the set of shards is unchanged
- [ ] 4.5 Stop a shard task; verify the new task registers under the same name
- [ ] 4.6 Deploy again with a new tag; verify the old task stops before the new one starts for every service
- [ ] 4.7 Delete the stack and deploy again; verify no manual cleanup is needed, and record the time and what broke
- [x] 4.8 Run the M2 benchmark against the coordinator on EFS; record the results next to the local results

## 5. Documents

- [x] 5.1 Write the ADR that replaces ADR-0007 (Fargate, EFS, Cloud Map, ECS Exec); verify the options and the decision match `design.md`
- [ ] 5.2 Update `README.md` with the deploy, update, verify, and delete steps; verify by following them
- [x] 5.3 Revise the `app-stack` delta and the infrastructure design of `add-replication` for tasks and EFS access points; verify it no longer mentions instances or the root disk
