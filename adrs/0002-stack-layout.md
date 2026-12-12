# ADR-0002: Stack layout

- **Milestone:** M1 — Infrastructure setup

## Glossary

- **Nested stack:** a stack that is created as a resource of another (root)
  stack and is changed only through it.
- **Outputs:** values that a template publishes after it is deployed, for
  example the ID of the VPC.
- **Export / `Fn::ImportValue`:** a way to share an output between separate
  stacks by a global name. While one stack imports it, the export cannot be
  changed.
- **`!Ref`, `!GetAtt`:** CloudFormation functions. `!Ref` gives the ID of a
  resource or the value of a parameter. `!GetAtt` gives one attribute of a
  resource or one output of a child stack.
- **Route table:** the rules that say where the traffic of a subnet goes.

## Context

ADR-0001 chose CloudFormation. A CloudFormation stack is the unit of
deployment: one template, created, updated, and deleted as a whole. This
ADR decides how the infrastructure is split into stacks.

- **Recreatability.** The whole infrastructure must be torn down and
  brought back from IaC alone, and the time it takes is recorded.
- **CI/CD from M2.** A pipeline deploys the infrastructure, and the
  application will change much more often than the network.
- **Two layers that change at different rates:**
  - **Network** is the foundation: the VPC, subnets, IGW (Internet
    Gateway), and route tables. It rarely changes, and everything else
    depends on it.
  - **Application** is stateless. It is easy to shard, and it will be
    updated constantly.

## Decision

Use **nested stacks**: one root stack with a network child stack and an
application child stack.

1. One command deploys or deletes everything, which keeps the
   recreatability test simple.
2. CloudFormation orders the children itself: network first on create,
   last on delete.
3. Values pass through the root stack, so there are no global export
   names and no export locks.
4. Network and application live in separate templates.
5. A child template can be reused with different parameters, for example
   one application template per shard.

### Consequences

- The application cannot be deployed on its own. Every change goes
  through the root stack.
- The blast radius is larger than with separate stacks (see
  [Blast radius](#blast-radius)).
- Child templates must be uploaded to an S3 bucket before deploying. A
  sandbox reset can delete the bucket, so it must be recreated before
  each deploy.

## Considered options

### Option 1: Single stack

Network and application resources are in one template. Resources
reference each other directly with `!Ref` and `!GetAtt`.

```yaml
# template.yaml (CIDR values are placeholders)
AWSTemplateFormatVersion: "2010-09-09"

Parameters:
  VpcCidr:
    Type: String
    Default: 10.0.0.0/16

Resources:
  # Network
  Vpc:
    Type: AWS::EC2::VPC
    Properties:
      CidrBlock: !Ref VpcCidr

  PrivateSubnet:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref Vpc
      CidrBlock: 10.0.1.0/24

  # Application
  AppSecurityGroup:
    Type: AWS::EC2::SecurityGroup
    Properties:
      GroupDescription: Application
      VpcId: !Ref Vpc
```

```bash
aws cloudformation deploy --stack-name capstone --template-file template.yaml
aws cloudformation delete-stack --stack-name capstone
```

**Passing values:** `!Ref Vpc` inside the same template. Nothing to
declare or export.

### Option 2: Multiple stacks

Network and application are separate stacks with separate lifecycles.
The network stack exports values with `Outputs` and `Export`. The
application stack reads them with `Fn::ImportValue`.

```yaml
# network.yaml
AWSTemplateFormatVersion: "2010-09-09"

Resources:
  Vpc:
    Type: AWS::EC2::VPC
    Properties:
      CidrBlock: 10.0.0.0/16

  PrivateSubnet:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref Vpc
      CidrBlock: 10.0.1.0/24

Outputs:
  VpcId:
    Value: !Ref Vpc
    Export:
      Name: !Sub "${AWS::StackName}-VpcId"
  PrivateSubnetId:
    Value: !Ref PrivateSubnet
    Export:
      Name: !Sub "${AWS::StackName}-PrivateSubnetId"
```

```yaml
# app.yaml
AWSTemplateFormatVersion: "2010-09-09"

Parameters:
  NetworkStackName:
    Type: String
    Default: capstone-network

Resources:
  AppSecurityGroup:
    Type: AWS::EC2::SecurityGroup
    Properties:
      GroupDescription: Application
      VpcId:
        Fn::ImportValue: !Sub "${NetworkStackName}-VpcId"
```

```bash
# Deploy in dependency order
aws cloudformation deploy --stack-name capstone-network --template-file network.yaml
aws cloudformation deploy --stack-name capstone-app --template-file app.yaml

# Delete in reverse order
aws cloudformation delete-stack --stack-name capstone-app
aws cloudformation wait stack-delete-complete --stack-name capstone-app
aws cloudformation delete-stack --stack-name capstone-network
```

**Passing values:** export and import.

- Export names must be unique per account and region.
- While any stack imports an export, CloudFormation refuses to change or
  delete that export, and the exporting stack cannot be deleted.
- Stacks must be deployed in dependency order and deleted in reverse.
  Nothing enforces this order except the lock above.

### Option 3: Nested stacks

A root stack creates the network and application stacks as resources of
type `AWS::CloudFormation::Stack`. Each child is a real stack, but it is
created, updated, and deleted only through the root.

```yaml
# root.yaml
AWSTemplateFormatVersion: "2010-09-09"

Resources:
  Network:
    Type: AWS::CloudFormation::Stack
    Properties:
      TemplateURL: network.yaml

  App:
    Type: AWS::CloudFormation::Stack
    Properties:
      TemplateURL: app.yaml
      Parameters:
        VpcId: !GetAtt Network.Outputs.VpcId
        PrivateSubnetId: !GetAtt Network.Outputs.PrivateSubnetId
```

```yaml
# network.yaml
AWSTemplateFormatVersion: "2010-09-09"

Resources:
  Vpc:
    Type: AWS::EC2::VPC
    Properties:
      CidrBlock: 10.0.0.0/16

  PrivateSubnet:
    Type: AWS::EC2::Subnet
    Properties:
      VpcId: !Ref Vpc
      CidrBlock: 10.0.1.0/24

Outputs:
  VpcId:
    Value: !Ref Vpc
  PrivateSubnetId:
    Value: !Ref PrivateSubnet
```

```yaml
# app.yaml
AWSTemplateFormatVersion: "2010-09-09"

Parameters:
  VpcId:
    Type: AWS::EC2::VPC::Id
  PrivateSubnetId:
    Type: AWS::EC2::Subnet::Id

Resources:
  AppSecurityGroup:
    Type: AWS::EC2::SecurityGroup
    Properties:
      GroupDescription: Application
      VpcId: !Ref VpcId
```

```bash
# Upload child templates to S3 and rewrite TemplateURL
aws cloudformation package --template-file root.yaml \
  --s3-bucket <templates-bucket> --output-template-file packaged.yaml

aws cloudformation deploy --stack-name capstone --template-file packaged.yaml
aws cloudformation delete-stack --stack-name capstone
```

**Passing values:** children cannot see each other. A value goes from
the network child's `Outputs`, through `!GetAtt` in the root, into the
application child's `Parameters`. Each value is declared in all three
places. No export names, no locks: when a network output changes, the
root passes the new value in the same update.

## Blast radius

Blast radius is how much breaks or changes when one deploy or one
failure goes wrong.

**Single stack.** Any update can touch any resource. A mistake made
while changing the application can replace the VPC and everything in
it. Deleting the stack deletes everything.

**Multiple stacks.** An application deploy cannot touch network
resources: they are in a different stack. Deleting the application
leaves the network. The export lock also stops the network stack from
being deleted while the application uses it. This is the smallest blast
radius.

**Nested stacks.** On a root update, CloudFormation updates only the
children whose template or parameters changed, and a rollback reverts
only those. Even so, nested stacks are closer to a single stack than to
multiple stacks:

- Deleting the root deletes everything, network included.
- One bad edit in the root template, for example a changed network
  parameter, can replace the network during what was meant to be an
  application deploy.
- If a child fails to roll back, the root ends in
  `UPDATE_ROLLBACK_FAILED` and blocks every change, network included,
  until it is fixed.
- The application cannot be deployed without going through the root.

## Comparison

| | Single stack | Multiple stacks | Nested stacks |
|---|---|---|---|
| Lifecycle | One | One per stack | One (through root) |
| Deploy / delete | One command | One per stack, in order | One command |
| Ordering | Automatic | Manual | Automatic |
| Passing values | `!Ref` / `!GetAtt` | `Export` / `Fn::ImportValue` | Child `Outputs` → root → child `Parameters` |
| Separate templates | No | Yes | Yes |
| Template reuse | No | Yes, as separate stacks | Yes, as children |
| Independent app deploy | No | Yes | No |
| Blast radius | Whole system | One stack | Whole system on delete or bad root edit |
| Extra setup | None | None | S3 bucket for child templates |
