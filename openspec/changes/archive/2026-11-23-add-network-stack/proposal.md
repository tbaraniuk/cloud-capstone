## Why

ADR-0001, ADR-0002, and ADR-0003 fix the IaC tool, the stack layout, and
the address ranges, but no template exists yet. The network is the
foundation every later component depends on, and M1 requires it to be
deployed and torn down from code alone.

## What Changes

- Add a root CloudFormation template that creates the network as a nested
  stack (`AWS::CloudFormation::Stack`), as decided in ADR-0002.
- Add a network child template with the VPC, subnets, IGW (Internet
  Gateway), NAT Gateway, and route tables, using the CIDR blocks from
  ADR-0003.
- Only `public-a` and `private-a` are created. `private-b`
  (`10.0.11.0/24`) stays reserved for M3 and is not provisioned.
- The application child stack is out of scope for this change.

## Capabilities

### New Capabilities

- `network-stack`: the root template and its network child stack — VPC,
  subnets, internet and NAT routing, and the outputs the application
  stack will consume.

### Modified Capabilities

None.

## Impact

- New files: `iac/root.yaml`, `iac/network.yaml`.
- `cfn-lint` is a dev dependency in `pyproject.toml` for verifying the templates.
  Deploying is optional.
- Deploying requires an S3 bucket for the child template
  (`aws cloudformation package`). The bucket is created with the AWS CLI
  before each deploy, because a sandbox reset can delete it.
- The NAT Gateway is billed hourly against the sandbox credit ceiling
  while the stack exists.
