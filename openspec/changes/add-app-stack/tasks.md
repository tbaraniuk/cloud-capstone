## 1. Sandbox check

- [ ] 1.1 Check that the sandbox allows EC2 and EFS; record the commands and results in `docs/`

## 2. Application

- [x] 2.1 Make the shard listen first and retry registration; verify with a test that starts the shard before the coordinator
- [x] 2.2 Write the `Dockerfile`; verify one coordinator and two shards run locally from the image and register
- [ ] 2.3 Add the CI workflow that pushes the image to ghcr.io, and make the package public; verify it can be pulled without credentials

## 3. Templates

- [x] 3.2 Set `EnableDnsHostnames` in `iac/network.yaml`; verify `cfn-lint` passes
- [x] 3.3 Rewrite `iac/app.yaml` for EC2 (instances, bastion, security groups, EFS, UserData) and delete `iac/ecr.yaml`; verify `cfn-lint` passes
- [ ] 3.4 Pass the new parameters to the `App` stack in `iac/root.yaml`; verify the root stack deploys

- [ ] 3.5 Add the manual deploy workflow; verify a run from GitHub deploys the root stack

## 4. Verification

- [ ] 4.1 From the bastion, register a table and create and read records; verify both shards hold records
- [ ] 4.2 Verify the bastion cannot connect to the service port of a shard
- [ ] 4.3 Reboot the coordinator and a shard instance; verify tables remain and the set of shards is unchanged
- [ ] 4.4 Delete the stack and deploy again; record the time and what broke
- [ ] 4.5 Add the deploy, update, verify, and delete steps to `README.md`; verify by following them
