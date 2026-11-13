## Context

See proposal.md for motivation. Constraints come from the ADRs:
CloudFormation YAML deployed with the AWS CLI (ADR-0001), a root stack
with nested children (ADR-0002), and the CIDR table in ADR-0003. Child
templates must be uploaded to S3 with `aws cloudformation package` before
deploy, and the sandbox can delete that bucket on reset.

## Goals / Non-Goals

**Goals:**
- `iac/root.yaml` and `iac/network.yaml` that deploy and delete with
  one command each.
- Templates are verified without deploying. Deploying is optional.

**Non-Goals:**
- Application child stack, security groups, instances.
- `private-b` and a second Availability Zone.
- A CI/CD pipeline (M2).

## Decisions

### File layout

`iac/root.yaml` holds only the `Network` resource of type
`AWS::CloudFormation::Stack` with `TemplateURL: network.yaml` (a relative
path that `aws cloudformation package` rewrites to the S3 URL).
`iac/network.yaml` holds all network resources and their outputs.

### CIDR blocks are literals in the network template

ADR-0003 fixes the ranges, and `CidrBlock` changes force replacement of
the VPC or subnet. Literal values make an accidental change visible in
the template diff. Alternative: template parameters with defaults —
rejected, because a parameter override at deploy time could replace the
network without any change to the template.

### Availability Zone

Both subnets use `!Select [0, !GetAZs ""]`, so the template has no
hard-coded zone name and works in any sandbox region.

### Resources in the network template

| Resource | Type | Notes |
|---|---|---|
| `Vpc` | `AWS::EC2::VPC` | `10.0.0.0/16` |
| `InternetGateway` | `AWS::EC2::InternetGateway` | |
| `InternetGatewayAttachment` | `AWS::EC2::VPCGatewayAttachment` | |
| `PublicSubnetA` | `AWS::EC2::Subnet` | `10.0.0.0/24` |
| `PrivateSubnetA` | `AWS::EC2::Subnet` | `10.0.10.0/24` |
| `NatEip` | `AWS::EC2::EIP` | `Domain: vpc`, `DependsOn: InternetGatewayAttachment` |
| `NatGateway` | `AWS::EC2::NatGateway` | In `PublicSubnetA` |
| `PublicRouteTable` | `AWS::EC2::RouteTable` | |
| `PublicDefaultRoute` | `AWS::EC2::Route` | `0.0.0.0/0` → IGW, `DependsOn: InternetGatewayAttachment` |
| `PublicSubnetARouteTableAssociation` | `AWS::EC2::SubnetRouteTableAssociation` | |
| `PrivateRouteTable` | `AWS::EC2::RouteTable` | |
| `PrivateDefaultRoute` | `AWS::EC2::Route` | `0.0.0.0/0` → NAT Gateway |
| `PrivateSubnetARouteTableAssociation` | `AWS::EC2::SubnetRouteTableAssociation` | |

The `DependsOn: InternetGatewayAttachment` entries are needed because
CloudFormation cannot infer them: a route to the IGW or an EIP for a NAT
Gateway fails if the IGW is not yet attached, and on delete the
attachment must be removed after them.

Outputs: `VpcId`, `PublicSubnetAId`, `PrivateSubnetAId`, without `Export`.

### Deploy commands

```bash
aws s3 mb s3://<templates-bucket>
aws cloudformation package --template-file iac/root.yaml \
  --s3-bucket <templates-bucket> --output-template-file packaged.yaml
aws cloudformation deploy --stack-name capstone --template-file packaged.yaml
aws cloudformation delete-stack --stack-name capstone
```

`packaged*.yaml` is already in `.gitignore`.

### Verification without deploy

`cfn-lint` (dev dependency in `pyproject.toml`, run with `uv run cfn-lint`) runs offline and checks
resource types, property values, references, and `DependsOn`.
`aws cloudformation validate-template` is AWS's own check; it needs
sandbox credentials but creates no resources. Values that come from the
ADRs (CIDR blocks, route targets, outputs) are checked manually against
the spec, because no linter knows them. Alternatives: rules in cfn-guard
(AWS CloudFormation Guard) or a script — rejected for now, because with
literal values they repeat the template; deploying and inspecting the
live stack — kept as an optional task group, because it costs sandbox
credits (NAT Gateway) and time.

## Risks / Trade-offs

- [NAT Gateway hourly cost against the sandbox credit ceiling] → Delete
  the root stack when not in use.
- [Sandbox reset deletes the templates bucket] → `aws s3 mb` runs before
  every package.
- [Root `UPDATE_ROLLBACK_FAILED` blocks all changes] → Accepted in
  ADR-0002.
