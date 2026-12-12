## 1. Sandbox check

- [x] 1.1 Check that the sandbox allows EC2 and EFS; record the commands and results in `docs/`

## 2. Application

- [x] 2.1 Make the shard listen first and retry registration; verify with a test that starts the shard before the coordinator
- [x] 2.2 Write the `Dockerfile`; verify one coordinator and two shards run locally from the image and register
- [x] 2.3 Add the CI workflow that pushes the image to ghcr.io, and make the package public; verify it can be pulled without credentials

## 3. Templates

- [x] 3.2 Set `EnableDnsHostnames` in `iac/network.yaml`; verify `cfn-lint` passes
- [x] 3.3 Rewrite `iac/app.yaml` for ECS on Fargate (cluster, services, EFS, Cloud Map, roles, security groups) and delete `iac/ecr.yaml`; verify `cfn-lint` passes
- [x] 3.4 Pass the new parameters to the `App` stack in `iac/root.yaml`; verify the root stack deploys

- [x] 3.5 Add the manual deploy workflow; verify a run from GitHub deploys the root stack
